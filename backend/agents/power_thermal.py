"""Agent 2: Cooling & Power Guardian (Hierarchical Baselines, Sensor-Fault Separation, Read-Only Outbox)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from backend.core.config import get_settings
from backend.core.datasets import DatasetRepository, get_dataset_repo
from backend.core.llm import llm_chat_json
from backend.core.plain_english import build_power_thermal_narrative
from backend.core.revenue import compute_cooling_optimization_metrics
from backend.core.schemas import (
    AlertOutboxItem,
    CoolingSynthesisResponse,
    PowerThermalEvaluationResult,
    RackBaselineSummary,
)


def compute_rack_baseline(
    df: pd.DataFrame,
    rack_id: str,
    gpu_model: str,
    cooling_architecture: str,
    min_rack_samples: int = 10,
    min_arch_samples: int = 5,
) -> RackBaselineSummary:
    """Build hierarchical baseline: rack_id -> gpu_model+cooling_architecture -> fleet fallback."""
    # Prefer healthy steady-state points if present so anomalies don't pollute baselines
    if "thermal_margin_tlimit_c" in df.columns and "hbm_memory_temp_c" in df.columns:
        healthy_mask = (df["thermal_margin_tlimit_c"] > 2.0) & (df["hbm_memory_temp_c"] < 93.0)
        if "inlet_air_or_coolant_c" in df.columns:
            healthy_mask &= df["inlet_air_or_coolant_c"] >= 10.0
        base_pool = df[healthy_mask] if healthy_mask.sum() >= 5 else df
    else:
        base_pool = df

    rack_slice = base_pool[base_pool["rack_id"] == rack_id]
    if len(rack_slice) >= min_rack_samples:
        source = "rack_id_specific"
        chosen = rack_slice
    else:
        arch_slice = base_pool[
            (base_pool["gpu_model"] == gpu_model)
            & (base_pool["cooling_architecture"] == cooling_architecture)
        ]
        if len(arch_slice) >= min_arch_samples:
            source = "gpu_model_and_cooling_arch"
            chosen = arch_slice
        else:
            source = "fleet_fallback"
            chosen = base_pool if len(base_pool) > 0 else df

    return RackBaselineSummary(
        rack_id=rack_id,
        baseline_source=source,  # type: ignore[arg-type]
        sample_count=int(len(chosen)),
        mean_gpu_core_temp_c=round(float(chosen["gpu_core_temp_c"].mean()), 2),
        std_gpu_core_temp_c=round(max(0.5, float(chosen["gpu_core_temp_c"].std(ddof=0) or 1.0)), 2),
        mean_hbm_temp_c=round(float(chosen["hbm_memory_temp_c"].mean()), 2),
        std_hbm_temp_c=round(max(0.5, float(chosen["hbm_memory_temp_c"].std(ddof=0) or 1.0)), 2),
        mean_tlimit_c=round(float(chosen["thermal_margin_tlimit_c"].mean()), 2),
        mean_cdu_flow_lpm=round(float(chosen["cdu_flow_rate_lpm"].mean()), 3),
        std_cdu_flow_lpm=round(max(0.05, float(chosen["cdu_flow_rate_lpm"].std(ddof=0) or 0.1)), 3),
        mean_cdu_pressure_drop_kpa=round(float(chosen["cdu_pressure_drop_kpa"].mean()), 2),
        mean_coolant_delta_t_c=round(float(chosen["coolant_delta_t_c"].mean()), 2),
        mean_rack_power_kw=round(float(chosen["rack_power_draw_kw"].mean()), 2),
        rack_power_cap_kw=round(float(chosen["rack_power_cap_kw"].mean()), 2),
    )


def build_all_rack_baselines(df: pd.DataFrame) -> dict[str, RackBaselineSummary]:
    """Precompute hierarchical baselines for every rack in the dataset."""
    baselines: dict[str, RackBaselineSummary] = {}
    for rack_id, grp in df.groupby("rack_id"):
        first = grp.iloc[0]
        baselines[str(rack_id)] = compute_rack_baseline(
            df=df,
            rack_id=str(rack_id),
            gpu_model=str(first["gpu_model"]),
            cooling_architecture=str(first["cooling_architecture"]),
        )
    return baselines


def classify_power_thermal_row(
    row: dict[str, Any],
    baseline: RackBaselineSummary,
    repo: DatasetRepository | None = None,
) -> PowerThermalEvaluationResult:
    """Evaluate a single rack/GPU thermal & power telemetry point (strictly read-only)."""
    cooling_arch = str(row["cooling_architecture"])
    is_liquid = cooling_arch in ("DLC_Hybrid", "Direct_Liquid_ColdPlate")

    gpu_core_temp = float(row["gpu_core_temp_c"])
    hbm_temp = float(row["hbm_memory_temp_c"])
    tlimit = float(row["thermal_margin_tlimit_c"])
    flow_lpm = float(row["cdu_flow_rate_lpm"])
    pressure_kpa = float(row["cdu_pressure_drop_kpa"])
    inlet_temp = float(row["inlet_air_or_coolant_c"])
    return_temp = float(row["coolant_return_temp_c"])
    delta_t = float(row["coolant_delta_t_c"])
    rack_pwr = float(row["rack_power_draw_kw"])
    rack_cap = float(row["rack_power_cap_kw"])
    hw_slowdown = str(row["hw_thermal_slowdown_flag"]).upper() == "YES"
    job_throttled = str(row["job_throttled_flag"]).upper() == "YES"

    # Compute energy KPI if missing or validate existing reading
    gpu_avg_power_w = float(row["gpu_avg_power_w"])
    pue = float(row["facility_pue"])
    computed_energy_kwh = round((gpu_avg_power_w / 1000.0) * pue, 3)
    energy_kwh = float(row.get("energy_kwh_per_gpu_hr") or computed_energy_kwh)

    temp_z = round((gpu_core_temp - baseline.mean_gpu_core_temp_c) / max(0.5, baseline.std_gpu_core_temp_c), 2)
    flow_z = (
        round((flow_lpm - baseline.mean_cdu_flow_lpm) / max(0.05, baseline.std_cdu_flow_lpm), 2)
        if is_liquid
        else 0.0
    )

    # 1. Explicit Sensor Fault Separation:
    # Impossible telemetry spikes/zeros while GPU silicon, HBM, and TLIMIT margin remain completely normal.
    chips_thermally_healthy = gpu_core_temp < 85.0 and hbm_temp < 92.0 and tlimit > 2.0 and not hw_slowdown
    sensor_reasons: list[str] = []
    if chips_thermally_healthy:
        if is_liquid and (flow_lpm <= 0.0 or pressure_kpa <= 0.0):
            sensor_reasons.append(
                f"CDU telemetry reads 0.0 (flow={flow_lpm:.1f} L/min, pressure={pressure_kpa:.1f} kPa) "
                f"while GPU/HBM temps are normal ({gpu_core_temp:.1f}°C / {hbm_temp:.1f}°C)"
            )
        if inlet_temp < 5.0 or inlet_temp > 55.0:
            sensor_reasons.append(
                f"Physically impossible inlet sensor reading ({inlet_temp:.1f}°C) with normal GPU temp ({gpu_core_temp:.1f}°C)"
            )
        if delta_t < 0.0 or delta_t > 30.0:
            sensor_reasons.append(
                f"Impossible thermal delta-T ({delta_t:.1f}°C) contradicting normal chip thermal margin (+{tlimit:.1f}°C)"
            )
        if return_temp < inlet_temp and abs(return_temp - inlet_temp) > 2.0:
            sensor_reasons.append("Return temperature lower than supply temperature")

    is_sensor_fault = len(sensor_reasons) > 0

    # 2. Real Thermal / Cooling / Power Emergencies (only if NOT a sensor fault)
    emergency_reasons: list[str] = []
    if not is_sensor_fault:
        if tlimit <= -2.0:
            emergency_reasons.append(f"DCGM thermal margin breached TLIMIT ({tlimit:.1f}°C <= -2.0°C)")
        if hbm_temp >= 95.0:
            emergency_reasons.append(f"HBM3 memory temperature breach ({hbm_temp:.1f}°C >= 95.0°C)")
        if rack_pwr > rack_cap:
            emergency_reasons.append(f"Rack PDU power cap exceeded ({rack_pwr:.1f} kW > {rack_cap:.1f} kW)")
        if is_liquid and 0.0 < pressure_kpa < 22.0:
            emergency_reasons.append(f"Manifold pressure drop leak alert ({pressure_kpa:.1f} kPa < 22 kPa)")
        if is_liquid and 0.0 < flow_lpm < 1.9 and (tlimit <= 2.0 or hbm_temp >= 92.0 or delta_t >= 13.0):
            emergency_reasons.append(f"CDU coolant flow degradation ({flow_lpm:.2f} L/min < 1.9 L/min)")
        if not is_liquid and hw_slowdown and tlimit <= 1.5:
            emergency_reasons.append("Air CRAC thermal slowdown violation")
        if inlet_temp >= 29.0 and tlimit <= 2.0:
            emergency_reasons.append(f"Facility supply envelope breach (inlet {inlet_temp:.1f}°C)")

    is_real_emergency = len(emergency_reasons) > 0

    # Early warning drift (not yet failing)
    is_early_drift = (
        not is_sensor_fault
        and not is_real_emergency
        and (
            (is_liquid and 0.0 < flow_lpm < 2.1)
            or inlet_temp >= 27.5
            or tlimit <= 2.5
            or temp_z >= 2.5
        )
    )

    if is_sensor_fault:
        verdict = "FAIL"
        severity = "SENSOR_FAULT"
        fault_class = "Sensor_Telemetry_Fault"
        action = "Dispatch_Sensor_Calibration_Check"
        urgency = "LOW_CALIBRATION"
    elif is_real_emergency:
        verdict = "FAIL"
        severity = "CRITICAL"
        if rack_pwr > rack_cap and (tlimit <= -2.0 or hbm_temp >= 95.0):
            fault_class = "Compound_Power_Cap_And_Thermal_Slowdown"
            action = "Alert_Facility_And_SRE_Immediate_Triage"
        elif is_liquid and 0.0 < pressure_kpa < 22.0:
            fault_class = "Manifold_Pressure_Drop_Leak_Alert"
            action = "Alert_Onsite_Facility_Emergency_Inspection"
        elif rack_pwr > rack_cap:
            fault_class = "Rack_PDU_Power_Cap_Exceeded"
            action = "Alert_Capacity_Team_Power_Cap_Breach"
        elif is_liquid and 0.0 < flow_lpm < 1.9:
            fault_class = "CDU_Flow_Degradation_High_DeltaT"
            action = "Alert_Onsite_CDU_Pump_Inspection"
        elif hbm_temp >= 95.0 and tlimit > -2.0:
            fault_class = "HBM_Thermal_Limit_Breach"
            action = "Alert_SRE_Inspect_ColdPlate_TIM"
        elif inlet_temp >= 28.5:
            fault_class = "ASHRAE_Thermal_Envelope_Breach"
            action = "Alert_Facility_HVAC_Chiller_Team"
        else:
            fault_class = "GPU_TEMP_HW_SLOWDOWN_VIOLATION"
            action = "Alert_Onsite_CRAC_Inspection"
        urgency = "CRITICAL"
    elif is_early_drift:
        verdict = "PASS"
        severity = "WARNING"
        fault_class = "Early_CDU_Flow_Drift" if (is_liquid and flow_lpm < 2.1) else "Early_Inlet_Temp_Drift"
        action = "Monitor_CDU_Loop_Early_Warning" if is_liquid else "Monitor_Facility_Supply_Temp"
        urgency = "ELEVATED_WATCH"
    else:
        verdict = "PASS"
        severity = "OK"
        fault_class = "Optimal"
        action = "Normal_Operation"
        urgency = "NORMAL"

    narrative = build_power_thermal_narrative(
        rack_id=str(row["rack_id"]),
        node_id=str(row["node_id"]),
        cooling_arch=cooling_arch,
        is_sensor_fault=is_sensor_fault,
        sensor_reasons=sensor_reasons,
        is_thermal_emergency=is_real_emergency,
        emergency_reasons=emergency_reasons,
        tlimit_c=tlimit,
        hbm_temp_c=hbm_temp,
        flow_lpm=flow_lpm,
        pressure_kpa=pressure_kpa,
        rack_power_kw=rack_pwr,
        rack_cap_kw=rack_cap,
        job_throttled=job_throttled,
        active_job_id=str(row["active_job_id"]),
        recommended_action=action,
    )

    raw_telemetry = {
        "chiller_plant_status": str(row["chiller_plant_status"]),
        "facility_supply_water_c": float(row["facility_supply_water_c"]),
        "cdu_approach_temp_c": float(row["cdu_approach_temp_c"]),
        "gpu_avg_power_w": gpu_avg_power_w,
        "gpu_tdp_limit_w": int(row["gpu_tdp_limit_w"]),
        "rack_power_draw_kw": rack_pwr,
        "rack_power_cap_kw": rack_cap,
        "gpu_core_temp_c": gpu_core_temp,
        "hbm_memory_temp_c": hbm_temp,
        "thermal_margin_tlimit_c": tlimit,
        "inlet_air_or_coolant_c": inlet_temp,
        "coolant_return_temp_c": return_temp,
        "coolant_delta_t_c": delta_t,
        "cdu_flow_rate_lpm": flow_lpm,
        "cdu_pressure_drop_kpa": pressure_kpa,
        "facility_pue": pue,
        "energy_kwh_per_gpu_hr": energy_kwh,
        "ashrae_class": str(row["ashrae_class"]),
    }

    opt = compute_cooling_optimization_metrics(
        row=row,
        mean_cdu_flow_lpm=baseline.mean_cdu_flow_lpm,
        is_sensor_fault=is_sensor_fault,
        is_real_emergency=is_real_emergency,
        repo=repo or get_dataset_repo(),
    )

    return PowerThermalEvaluationResult(
        record_id=str(row["record_id"]),
        timestamp_utc=str(row["timestamp_utc"]),
        region=str(row["region"]),
        cluster_id=str(row["cluster_id"]),
        rack_id=str(row["rack_id"]),
        cdu_id=str(row["cdu_id"]),
        node_id=str(row["node_id"]),
        gpu_id=str(row["gpu_id"]),
        gpu_model=str(row["gpu_model"]),
        cooling_architecture=cooling_arch,
        active_job_id=str(row["active_job_id"]),
        job_throttled_flag=str(row["job_throttled_flag"]),
        hw_thermal_slowdown_flag=str(row["hw_thermal_slowdown_flag"]),
        energy_kwh_per_gpu_hr=energy_kwh,
        facility_pue=pue,
        baseline_source=baseline.baseline_source,
        baseline_temp_zscore=temp_z,
        baseline_flow_zscore=flow_z,
        is_sensor_fault=is_sensor_fault,
        sensor_fault_reasons=sensor_reasons,
        is_real_thermal_emergency=is_real_emergency,
        thermal_emergency_reasons=emergency_reasons,
        predicted_verdict=verdict,
        fault_class=fault_class,
        urgency_level=urgency,
        severity=severity,
        recommended_facility_action=action,
        raw_telemetry=raw_telemetry,
        narrative=narrative,
        throttling_risk_score=opt["throttling_risk_score"],
        cooling_efficiency_pct=opt["cooling_efficiency_pct"],
        projected_power_savings_kw=opt["projected_power_savings_kw"],
        projected_pue_delta=opt["projected_pue_delta"],
        goodput_preserved_pct=opt["goodput_preserved_pct"],
        estimated_revenue_protected_usd=opt["estimated_revenue_protected_usd"],
        recommended_setpoint=opt["recommended_setpoint"],
        active_gpu_count=opt["active_gpu_count"],
        rack_gpu_count=opt["rack_gpu_count"],
        severity_tier=opt["severity_tier"],
        tile_hex=opt["tile_hex"],
    )


def evaluate_power_thermal_batch(
    current_df: pd.DataFrame,
    baselines: dict[str, RackBaselineSummary] | None = None,
    repo: DatasetRepository | None = None,
) -> list[PowerThermalEvaluationResult]:
    """Evaluate a batch of 25 rack telemetry rows cleanly."""
    repo = repo or get_dataset_repo()
    if baselines is None:
        baselines = build_all_rack_baselines(repo.power_thermal_df)

    results: list[PowerThermalEvaluationResult] = []
    for row in current_df.to_dict(orient="records"):
        rack_id = str(row["rack_id"])
        baseline = baselines.get(rack_id) or compute_rack_baseline(
            repo.power_thermal_df,
            rack_id=rack_id,
            gpu_model=str(row["gpu_model"]),
            cooling_architecture=str(row["cooling_architecture"]),
        )
        results.append(classify_power_thermal_row(row, baseline, repo=repo))
    return results


async def synthesize_cooling_tradeoff_with_llm(
    ev: PowerThermalEvaluationResult,
    db: Any = None,
) -> CoolingSynthesisResponse:
    """Synthesize rack/CDU thermal trends and operational trade-offs of proposed setpoint changes."""
    ctx = {
        "rack_id": ev.rack_id,
        "cdu_id": ev.cdu_id,
        "cooling_architecture": ev.cooling_architecture,
        "throttling_risk_score": ev.throttling_risk_score,
        "is_sensor_fault": ev.is_sensor_fault,
        "is_real_thermal_emergency": ev.is_real_thermal_emergency,
        "projected_power_savings_kw": ev.projected_power_savings_kw,
        "projected_pue_delta": ev.projected_pue_delta,
        "goodput_preserved_pct": ev.goodput_preserved_pct,
        "estimated_revenue_protected_usd": ev.estimated_revenue_protected_usd,
        "recommended_setpoint": ev.recommended_setpoint,
        "raw_telemetry": ev.raw_telemetry,
    }
    parsed, cfg = await llm_chat_json(
        [
            {
                "role": "system",
                "content": (
                    "You are a Data Center Liquid Cooling Architect. Synthesize thermal trends across the rack/CDU "
                    "and explain the operational trade-off of the proposed adjustment using ONLY the provided JSON. "
                    "Return JSON with keys: 'thermal_trend_summary' (2 sentences) and 'operational_tradeoff' (2 sentences)."
                ),
            },
            {"role": "user", "content": str(ctx)},
        ],
        temperature=0.2,
        max_tokens=700,
        timeout=12.0,
        db=db,
    )

    if parsed and parsed.get("thermal_trend_summary"):
        trend = str(parsed["thermal_trend_summary"])
        tradeoff = str(parsed.get("operational_tradeoff") or ev.narrative.why_it_matters)
        used_llm = True
    else:
        trend = f"{ev.narrative.plain_title}. {ev.narrative.what_happened}"
        sp = ev.recommended_setpoint or {}
        if ev.is_sensor_fault:
            tradeoff = (
                "Because GPU junction and HBM temperatures are healthy, keeping cooling valves locked unchanged "
                f"avoids unnecessary energy spikes and preserves {ev.goodput_preserved_pct:.1f}% compute goodput across {ev.active_gpu_count} GPUs."
            )
        elif ev.throttling_risk_score >= 45.0:
            tradeoff = (
                f"Proposed HITL setpoint ({sp.get('summary', 'Increase cooling flow')}) trades minimal pump draw "
                f"for {ev.goodput_preserved_pct:.1f}% compute goodput recovery and {ev.projected_power_savings_kw:.2f} kW "
                f"net cooling efficiency gain."
            )
        else:
            tradeoff = (
                f"Thermal headroom (+{ev.raw_telemetry.get('thermal_margin_tlimit_c', 0)}°C) is strong; "
                f"proposed setpoint ({sp.get('summary', 'Maintain baseline')}) trims {ev.projected_power_savings_kw:.2f} kW "
                f"cooling overhead (PUE delta {ev.projected_pue_delta:+.3f}) without inducing GPU clock throttling."
            )
        used_llm = False

    return CoolingSynthesisResponse(
        rack_id=ev.rack_id,
        throttling_risk_score=ev.throttling_risk_score,
        projected_power_savings_kw=ev.projected_power_savings_kw,
        goodput_preserved_pct=ev.goodput_preserved_pct,
        estimated_revenue_protected_usd=ev.estimated_revenue_protected_usd,
        thermal_trend_summary=trend,
        operational_tradeoff=tradeoff,
        proposed_setpoint=ev.recommended_setpoint,
        used_llm=used_llm,
        provider=cfg.provider,
        model=cfg.model,
    )


def build_outbox_alerts(
    tick_id: int,
    evaluations: list[PowerThermalEvaluationResult],
) -> list[AlertOutboxItem]:
    """Pluggable read-only alert dispatcher creating webhook + email outbox records."""
    settings = get_settings()
    items: list[AlertOutboxItem] = []
    for ev in evaluations:
        if ev.severity in ("CRITICAL", "SENSOR_FAULT", "WARNING"):
            payload = {
                "tick_id": tick_id,
                "record_id": ev.record_id,
                "rack_id": ev.rack_id,
                "cdu_id": ev.cdu_id,
                "node_id": ev.node_id,
                "fault_class": ev.fault_class,
                "is_sensor_fault": ev.is_sensor_fault,
                "is_real_thermal_emergency": ev.is_real_thermal_emergency,
                "recommended_facility_action": ev.recommended_facility_action,
                "read_only_mode": ev.read_only_guarantee,
                "plain_title": ev.narrative.plain_title,
                "what_happened": ev.narrative.what_happened,
            }
            if ev.severity in ("CRITICAL", "SENSOR_FAULT"):
                items.append(
                    AlertOutboxItem(
                        tick_id=tick_id,
                        timestamp_utc=ev.timestamp_utc,
                        channel="webhook",
                        target=settings.alert_webhook_url or "outbox://webhook/facility-alerts",
                        severity=ev.severity,
                        rack_id=ev.rack_id,
                        node_id=ev.node_id,
                        fault_classification=ev.fault_class,
                        plain_summary=ev.narrative.plain_title,
                        payload_json=payload,
                        status="DISPATCHED_SIMULATED",
                    )
                )
            if ev.severity == "CRITICAL":
                items.append(
                    AlertOutboxItem(
                        tick_id=tick_id,
                        timestamp_utc=ev.timestamp_utc,
                        channel="email",
                        target=settings.alert_email_to,
                        severity=ev.severity,
                        rack_id=ev.rack_id,
                        node_id=ev.node_id,
                        fault_classification=ev.fault_class,
                        plain_summary=f"[{ev.rack_id}] {ev.narrative.plain_title}",
                        payload_json=payload,
                        status="DISPATCHED_SIMULATED",
                    )
                )
    return items
