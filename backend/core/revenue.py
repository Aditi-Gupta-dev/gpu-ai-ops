"""Deterministic risk scoring, semantic tile colors, and revenue-at-risk / savings math.

All scoring, thermal risk indices, blast-radius burn rates, and dollar amounts are computed
exclusively in deterministic Python using actual CoreWeave rate cards, job schedules,
and cluster topology — never delegated to an LLM.
"""

from __future__ import annotations

from typing import Any

from backend.core.datasets import DatasetRepository

# Exact semantic color scale from UI NOC heatmap specification
COLOR_HEALTHY = "#2EC48B"      # Emerald green (white text)
COLOR_WARNING = "#F8C136"      # Warm amber-yellow (dark text)
COLOR_HIGH_WARNING = "#EC9208" # Deep orange (dark text)
COLOR_CRITICAL = "#F9576E"     # Coral red (white text)

DEFAULT_HOURLY_RATES: dict[str, float] = {
    "H100_SXM5_80GB": 2.44,
    "H200_SXM_141GB": 3.31,
    "GB200_NVL72": 4.62,
}


def classify_risk_tier(
    score: float,
    *,
    is_critical_override: bool = False,
    is_warning_override: bool = False,
) -> tuple[str, str]:
    """Map deterministic 0-100 risk score to (severity_tier, hex_color)."""
    if is_critical_override or score >= 75.0:
        return "CRITICAL", COLOR_CRITICAL
    if score >= 50.0:
        return "HIGH_WARNING", COLOR_HIGH_WARNING
    if is_warning_override or score >= 25.0:
        return "WARNING", COLOR_WARNING
    return "HEALTHY", COLOR_HEALTHY


def get_gpu_hourly_rate(gpu_model: str, repo: DatasetRepository | None = None) -> float:
    """Resolve effective hourly USD rate per GPU from contract rate cards."""
    if repo is not None and gpu_model in repo.hourly_rate_by_gpu_model:
        return float(repo.hourly_rate_by_gpu_model[gpu_model])
    return float(DEFAULT_HOURLY_RATES.get(gpu_model, 2.85))


def _sla_multiplier(sla_tier: str | None) -> float:
    tier = (sla_tier or "").lower()
    if "platinum" in tier:
        return 1.5
    if "gold" in tier:
        return 1.25
    return 1.0


def resolve_node_job_context(
    *,
    node_id: str,
    gpu_model: str,
    active_job_id: str,
    repo: DatasetRepository,
) -> dict[str, Any]:
    """Return active GPU count, checkpoint interval, SLA tier, and hourly GPU rate for a node."""
    topo = repo.topology_by_node.get(node_id, {})
    node_gpu_count = int(topo.get("gpu_count", 72 if "GB200" in gpu_model else 8) or 8)
    job = repo.jobs_by_id.get(active_job_id)
    if job is None and active_job_id != "IDLE_NO_JOB":
        jobs = repo.jobs_by_node.get(node_id, [])
        job = jobs[0] if jobs else None

    if job is not None and active_job_id != "IDLE_NO_JOB":
        active_gpus = int(job.get("gpus_allocated", node_gpu_count) or node_gpu_count)
        checkpoint_min = int(job.get("checkpoint_interval_min", 30) or 30)
        sla_tier = str(job.get("sla_tier", "Standard_OnDemand"))
        workload_type = str(job.get("workload_type", "LLM_Pretraining"))
        interruptible = str(job.get("interruptible_flag", "YES")).upper() == "YES"
    else:
        active_gpus = 0
        checkpoint_min = 30
        sla_tier = "Idle_Capacity"
        workload_type = "IDLE"
        interruptible = True

    hourly_rate = get_gpu_hourly_rate(gpu_model, repo)
    return {
        "node_gpu_count": node_gpu_count,
        "active_gpus": active_gpus,
        "checkpoint_interval_min": checkpoint_min,
        "sla_tier": sla_tier,
        "workload_type": workload_type,
        "interruptible": interruptible,
        "hourly_rate_usd": hourly_rate,
    }


def compute_node_failure_metrics(
    *,
    row: dict[str, Any],
    rt_prob: float,
    f72_prob: float,
    guardrail_triggered: bool,
    repo: DatasetRepository,
) -> dict[str, Any]:
    """Compute Agent 1 deterministic risk score (0-100), fabric/ECC health, and revenue at risk."""
    node_id = str(row["node_id"])
    gpu_model = str(row["gpu_model"])
    active_job_id = str(row.get("active_job_id", "IDLE_NO_JOB"))

    xid = int(row.get("xid_error_code", 0) or 0)
    hbm_rows = int(row.get("hbm_remapped_rows", 0) or 0)
    sram_dbe = int(row.get("sram_dbe_count", 0) or 0)
    pcie_replay = float(row.get("pcie_replay_per_min", 0.0) or 0.0)
    nvlink_crc = int(row.get("nvlink_crc_flit_errors", 0) or 0)
    nvlink_active = int(row.get("nvlink_active_links", 18) or 18)
    ib_rate = int(row.get("ib_port_rate_gbps", 400) or 400)
    ib_sym = int(row.get("ib_symbol_errors_15m", 0) or 0)
    gpu_temp = float(row.get("gpu_temp_c", 65.0) or 65.0)
    gpu_power = float(row.get("gpu_power_w", 450.0) or 450.0)
    hbm_vel = float(row.get("hbm_remap_vel_24h", 0.0) or 0.0)

    # Deterministic GPU clock throttling proxy (0-45%)
    thermal_throttle = max(0.0, (gpu_temp - 78.0) * 1.4)
    pcie_throttle = min(15.0, pcie_replay * 1.1)
    xid_throttle = 18.0 if xid in (48, 64, 74, 79, 95) else (4.0 if xid > 0 else 0.0)
    clock_throttling_pct = round(min(45.0, max(0.0, thermal_throttle + pcie_throttle + xid_throttle)), 1)

    # Deterministic ECC / XID error rate index (errors per 15m normalized)
    ecc_xid_error_rate = round(
        sram_dbe * 3.0 + max(0.0, hbm_vel) * 0.4 + (10.0 if xid in (48, 64, 74, 79, 95) else (2.0 if xid > 0 else 0.0)),
        2,
    )

    # Deterministic NVLink / InfiniBand fabric health (0-100%)
    expected_nvlink = 18.0
    nvlink_link_ratio = min(1.0, max(0.0, nvlink_active / expected_nvlink))
    ib_rate_ratio = min(1.0, max(0.0, ib_rate / 400.0))
    crc_penalty = min(35.0, nvlink_crc * 0.22)
    sym_penalty = min(20.0, ib_sym * 0.05)
    pcie_penalty = min(20.0, pcie_replay * 1.5)
    nvlink_fabric_health_pct = round(
        max(
            5.0,
            min(
                100.0,
                (0.45 * nvlink_link_ratio + 0.55 * ib_rate_ratio) * 100.0
                - crc_penalty
                - sym_penalty
                - pcie_penalty,
            ),
        ),
        1,
    )

    # Deterministic 0-100 node failure risk score
    ml_component = max(rt_prob, f72_prob * 0.92) * 65.0
    hw_penalty = (
        (16.0 if xid in (48, 64, 74, 79, 95) else (4.0 if xid > 0 else 0.0))
        + min(10.0, (hbm_rows / 512.0) * 10.0)
        + min(8.0, sram_dbe * 2.5)
        + min(8.0, pcie_replay * 0.8)
        + min(8.0, nvlink_crc * 0.06)
        + (10.0 if ib_rate < 400 else 0.0)
        + min(6.0, clock_throttling_pct * 0.15)
    )
    risk_score = min(100.0, ml_component + hw_penalty)
    if guardrail_triggered:
        risk_score = max(risk_score, 91.0)
    node_failure_risk_score = round(risk_score, 1)

    job_ctx = resolve_node_job_context(
        node_id=node_id,
        gpu_model=gpu_model,
        active_job_id=active_job_id,
        repo=repo,
    )
    billable_gpus = job_ctx["active_gpus"] if job_ctx["active_gpus"] > 0 else job_ctx["node_gpu_count"]
    rollback_hours = job_ctx["checkpoint_interval_min"] / 60.0
    crash_recovery_hours = 1.5 if job_ctx["active_gpus"] > 0 else 1.0
    risk_factor = max(0.0, node_failure_risk_score / 100.0)

    # Only quantify meaningful financial exposure once risk reaches watch/elevated levels or active fault
    exposure_weight = risk_factor if node_failure_risk_score >= 25.0 else risk_factor * 0.15
    gpu_hours_at_risk = round(
        billable_gpus * (rollback_hours + crash_recovery_hours) * exposure_weight,
        2,
    )
    sla_mult = _sla_multiplier(job_ctx["sla_tier"])
    estimated_revenue_at_risk_usd = round(
        gpu_hours_at_risk * job_ctx["hourly_rate_usd"] * sla_mult,
        2,
    )
    goodput_at_risk_pct = round(min(100.0, clock_throttling_pct * 0.6 + node_failure_risk_score * 0.25), 1)
    tier, tile_hex = classify_risk_tier(
        node_failure_risk_score,
        is_critical_override=guardrail_triggered,
    )

    return {
        "node_failure_risk_score": node_failure_risk_score,
        "clock_throttling_pct": clock_throttling_pct,
        "ecc_xid_error_rate": ecc_xid_error_rate,
        "nvlink_fabric_health_pct": nvlink_fabric_health_pct,
        "active_gpu_count": job_ctx["active_gpus"],
        "node_gpu_count": job_ctx["node_gpu_count"],
        "checkpoint_interval_min": job_ctx["checkpoint_interval_min"],
        "sla_tier": job_ctx["sla_tier"],
        "hourly_gpu_rate_usd": job_ctx["hourly_rate_usd"],
        "gpu_hours_at_risk": gpu_hours_at_risk,
        "estimated_revenue_at_risk_usd": estimated_revenue_at_risk_usd,
        "goodput_at_risk_pct": goodput_at_risk_pct,
        "severity_tier": tier,
        "tile_hex": tile_hex,
        "gpu_power_w": gpu_power,
    }


def compute_cooling_optimization_metrics(
    *,
    row: dict[str, Any],
    mean_cdu_flow_lpm: float,
    is_sensor_fault: bool,
    is_real_emergency: bool,
    repo: DatasetRepository,
) -> dict[str, Any]:
    """Compute Agent 2 deterministic throttling risk (0-100), power savings, goodput preserved & setpoint proposal."""
    rack_id = str(row["rack_id"])
    node_id = str(row["node_id"])
    gpu_model = str(row["gpu_model"])
    cooling_arch = str(row["cooling_architecture"])
    is_liquid = cooling_arch in ("DLC_Hybrid", "Direct_Liquid_ColdPlate")

    gpu_core_temp = float(row["gpu_core_temp_c"])
    hbm_temp = float(row["hbm_memory_temp_c"])
    tlimit = float(row["thermal_margin_tlimit_c"])
    flow_lpm = float(row["cdu_flow_rate_lpm"])
    pressure_kpa = float(row["cdu_pressure_drop_kpa"])
    inlet_temp = float(row["inlet_air_or_coolant_c"])
    delta_t = float(row["coolant_delta_t_c"])
    rack_pwr = float(row["rack_power_draw_kw"])
    rack_cap = max(1.0, float(row["rack_power_cap_kw"]))
    pue = float(row["facility_pue"])
    hw_slowdown = str(row["hw_thermal_slowdown_flag"]).upper() == "YES"
    job_throttled = str(row["job_throttled_flag"]).upper() == "YES"

    if is_sensor_fault:
        throttling_risk_score = 32.0  # Telemetry sensor warning; silicon is healthy
    else:
        tlimit_pen = max(0.0, (10.0 - tlimit) * 4.8)
        hbm_pen = max(0.0, (hbm_temp - 80.0) * 2.4)
        core_pen = max(0.0, (gpu_core_temp - 72.0) * 1.8)
        flow_pen = (
            max(0.0, (mean_cdu_flow_lpm - flow_lpm) * 35.0)
            if is_liquid and flow_lpm > 0
            else 0.0
        )
        pressure_pen = max(0.0, (28.0 - pressure_kpa) * 2.2) if is_liquid and pressure_kpa > 0 else 0.0
        power_ratio = rack_pwr / rack_cap
        power_pen = max(0.0, (power_ratio - 0.85) * 90.0)
        slowdown_pen = (22.0 if hw_slowdown else 0.0) + (15.0 if job_throttled else 0.0)
        raw_score = min(100.0, tlimit_pen + hbm_pen + core_pen + flow_pen + pressure_pen + power_pen + slowdown_pen)
        if is_real_emergency:
            raw_score = max(raw_score, 84.0)
        throttling_risk_score = round(raw_score, 1)

    # Cooling Efficiency % (100% when PUE is near ideal 1.08 DLC / 1.25 Air & healthy delta-T)
    target_pue = 1.12 if is_liquid else 1.28
    pue_excess = max(0.0, pue - target_pue)
    approach_temp = float(row.get("cdu_approach_temp_c", 4.0) or 4.0)
    approach_pen = max(0.0, (approach_temp - 5.0) * 3.5)
    cooling_efficiency_pct = round(max(25.0, min(99.5, 98.0 - pue_excess * 95.0 - approach_pen)), 1)

    # Proposed setpoint adjustment & deterministic power/goodput trade-off
    job_ctx = resolve_node_job_context(
        node_id=node_id,
        gpu_model=gpu_model,
        active_job_id=str(row.get("active_job_id", "IDLE_NO_JOB")),
        repo=repo,
    )
    rack_gpus = max(job_ctx["node_gpu_count"], job_ctx["active_gpus"] or 8)
    hourly_rate = job_ctx["hourly_rate_usd"]

    pump_speed_delta_pct = 0.0
    inlet_temp_trim_c = 0.0
    workload_shift_pct = 0.0
    setpoint_summary = "Hold steady cooling baseline"

    if is_sensor_fault:
        setpoint_summary = "Lock valves unchanged — dispatch sensor calibration only"
        goodput_preserved_pct = 100.0
        projected_power_savings_kw = 0.0
        projected_pue_delta = 0.0
        estimated_revenue_protected_usd = round(rack_gpus * hourly_rate * 2.0, 2)  # Avoided false shutdown
    elif throttling_risk_score >= 45.0:
        pump_speed_delta_pct = 20.0 if is_liquid else 15.0
        inlet_temp_trim_c = -2.0
        workload_shift_pct = 15.0 if rack_pwr > rack_cap * 0.96 else 0.0
        setpoint_summary = (
            f"Pump +{pump_speed_delta_pct:.0f}%, Inlet {inlet_temp_trim_c:+.1f}°C"
            + (f", Shift {workload_shift_pct:.0f}% load" if workload_shift_pct > 0 else "")
        )
        # Prevented thermal throttling goodput loss (typically 10-24% effective throughput recovery)
        goodput_preserved_pct = round(min(28.0, 6.0 + throttling_risk_score * 0.22), 1)
        # Better thermal efficiency cuts leakage power slightly; pump takes minor power
        projected_power_savings_kw = round(max(0.4, rack_pwr * 0.035), 2)
        projected_pue_delta = round(-min(0.05, pue_excess * 0.35 + 0.01), 3)
        # 4-hour thermal window revenue protected from avoided throttling + SLA breach
        estimated_revenue_protected_usd = round(
            rack_gpus * hourly_rate * 4.0 * (goodput_preserved_pct / 100.0) * _sla_multiplier(job_ctx["sla_tier"]),
            2,
        )
    elif pue > target_pue + 0.04 and tlimit > 10.0:
        # Over-cooled rack opportunity: raise inlet slightly / trim pump speed to save power
        pump_speed_delta_pct = -10.0 if is_liquid else -8.0
        inlet_temp_trim_c = 1.5
        setpoint_summary = f"Eco-Trim: Pump {pump_speed_delta_pct:+.0f}%, Inlet {inlet_temp_trim_c:+.1f}°C"
        goodput_preserved_pct = 0.5
        projected_power_savings_kw = round(max(1.2, rack_pwr * (pue - target_pue) * 0.45), 2)
        projected_pue_delta = round(-min(0.06, (pue - target_pue) * 0.4), 3)
        # Power cost saving (~$0.12/kWh * 24h) + efficiency protection
        estimated_revenue_protected_usd = round(projected_power_savings_kw * 0.12 * 24.0 * 30.0 / 30.0 + 18.0, 2)
    else:
        goodput_preserved_pct = 0.0
        projected_power_savings_kw = 0.0
        projected_pue_delta = 0.0
        estimated_revenue_protected_usd = 0.0

    tier, tile_hex = classify_risk_tier(
        throttling_risk_score,
        is_critical_override=is_real_emergency,
        is_warning_override=is_sensor_fault,
    )

    return {
        "rack_id": rack_id,
        "throttling_risk_score": throttling_risk_score,
        "cooling_efficiency_pct": cooling_efficiency_pct,
        "projected_power_savings_kw": projected_power_savings_kw,
        "projected_pue_delta": projected_pue_delta,
        "goodput_preserved_pct": goodput_preserved_pct,
        "estimated_revenue_protected_usd": estimated_revenue_protected_usd,
        "recommended_setpoint": {
            "pump_speed_delta_pct": pump_speed_delta_pct,
            "inlet_temp_trim_c": inlet_temp_trim_c,
            "workload_shift_pct": workload_shift_pct,
            "summary": setpoint_summary,
        },
        "active_gpu_count": job_ctx["active_gpus"],
        "rack_gpu_count": rack_gpus,
        "severity_tier": tier,
        "tile_hex": tile_hex,
    }


def compute_incident_revenue_metrics(
    *,
    node_id: str,
    rack_id: str,
    root_cause_category: str,
    incident_severity: str,
    affected_gpu_count: int,
    affected_node_count: int,
    resolution_status: str,
    downtime_minutes: int,
    repo: DatasetRepository,
    is_contained: bool = False,
) -> dict[str, Any]:
    """Compute blast-radius scope, live USD/min burn rate, revenue at risk, and GPU-hours saved."""
    topo = repo.topology_by_node.get(node_id, {})
    gpu_model = str(topo.get("gpu_model", "H100_SXM5_80GB"))
    node_gpus = int(topo.get("gpu_count", 8) or 8)
    hourly_rate = get_gpu_hourly_rate(gpu_model, repo)

    if root_cause_category in ("THERMAL_COOLING",) and affected_node_count >= 2:
        blast_radius_scope = "CDU_POD"
    elif root_cause_category in ("INFINIBAND_NETWORK", "NVLINK_INTERCONNECT"):
        blast_radius_scope = "FABRIC_RAIL"
    elif root_cause_category == "POWER_INFRA" or affected_node_count >= 2:
        blast_radius_scope = "RACK"
    elif affected_gpu_count >= node_gpus:
        blast_radius_scope = "NODE"
    else:
        blast_radius_scope = "SINGLE_GPU"

    effective_gpus = max(affected_gpu_count, node_gpus * max(1, affected_node_count))
    sev_mult = {"P1": 1.6, "P2": 1.25, "P3": 0.6, "P4": 0.25}.get(incident_severity, 1.0)
    raw_burn_per_min = round((effective_gpus * hourly_rate / 60.0) * sev_mult, 2)

    closed_or_contained = (
        resolution_status in ("RESOLVED", "SUPPRESSED_MAINT") or is_contained
    )
    revenue_burn_usd_per_min = 0.0 if closed_or_contained else raw_burn_per_min

    # Automated triage compresses MTTR from ~45 min manual war-room down to ~6-12 min
    assumed_unmitigated_min = {"P1": 60.0, "P2": 45.0, "P3": 25.0, "P4": 10.0}.get(incident_severity, 30.0)
    mttr_saved_min = max(12.0, assumed_unmitigated_min - max(6.0, float(downtime_minutes or 8)))
    gpu_hours_saved = round((effective_gpus * mttr_saved_min) / 60.0, 2)
    estimated_revenue_at_risk_usd = round(raw_burn_per_min * assumed_unmitigated_min, 2)

    if closed_or_contained:
        tile_hex = COLOR_HEALTHY
        tier = "HEALTHY"
    elif incident_severity == "P1":
        tile_hex = COLOR_CRITICAL
        tier = "CRITICAL"
    elif incident_severity == "P2":
        tile_hex = COLOR_HIGH_WARNING
        tier = "HIGH_WARNING"
    else:
        tile_hex = COLOR_WARNING
        tier = "WARNING"

    return {
        "blast_radius_scope": blast_radius_scope,
        "effective_gpu_count": effective_gpus,
        "hourly_gpu_rate_usd": hourly_rate,
        "revenue_burn_usd_per_min": revenue_burn_usd_per_min,
        "raw_burn_usd_per_min": raw_burn_per_min,
        "estimated_revenue_at_risk_usd": estimated_revenue_at_risk_usd,
        "gpu_hours_saved": gpu_hours_saved,
        "severity_tier": tier,
        "tile_hex": tile_hex,
        "ib_leaf_switch_id": str(topo.get("ib_leaf_switch_id", "ib-leaf-01")),
        "ib_rail_group": str(topo.get("ib_rail_group", "rail-a")),
        "cdu_id": str(topo.get("cdu_id", "cdu-01")),
        "rack_id": rack_id or str(topo.get("rack_id", "rack-01")),
    }
