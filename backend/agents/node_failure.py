"""Agent 1: Health Watchdog (Node Failure Predictor + Hard Guardrails + Repair Slot Scheduler)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pandas as pd

from backend.core.datasets import DatasetRepository, get_dataset_repo
from backend.core.llm import llm_chat_json
from backend.core.plain_english import build_node_failure_narrative
from backend.core.revenue import compute_node_failure_metrics
from backend.core.schemas import (
    NodeDiagnosticResponse,
    NodeFailureScoreResult,
    RepairWindowSuggestion,
)
from backend.ml.features import CRITICAL_XIDS, FEATURE_COLUMNS, engineer_node_failure_features
from backend.ml.train import ensure_models_loaded


def enforce_node_guardrails(row: dict[str, Any]) -> list[str]:
    """Evaluate deterministic hardware failure guardrails on a single telemetry record."""
    reasons: list[str] = []
    xid = int(row.get("xid_error_code", 0))
    hbm_rows = int(row.get("hbm_remapped_rows", 0))
    pcie_replay = float(row.get("pcie_replay_per_min", 0.0))
    ib_rate = int(row.get("ib_port_rate_gbps", 400))
    nvlink_crc = int(row.get("nvlink_crc_flit_errors", 0))

    if xid in CRITICAL_XIDS:
        reasons.append(f"Critical NVIDIA Xid {xid} ({row.get('xid_error_category', 'Hardware Fault')})")
    if hbm_rows >= 490:
        reasons.append(f"HBM3 row remapping exhausted ({hbm_rows}/512 rows >= 490 RMA threshold)")
    if pcie_replay > 8.0:
        reasons.append(f"PCIe replay storm ({pcie_replay:.2f}/min > 8.0/min limit)")
    if ib_rate < 400:
        reasons.append(f"InfiniBand NDR link degraded ({ib_rate} Gbps < 400 Gbps)")
    if nvlink_crc > 100:
        reasons.append(f"NVLink CRC flit error burst ({nvlink_crc} > 100 critical limit)")
    return reasons


def suggest_zero_disruption_repair_window(
    *,
    node_id: str,
    timestamp_utc: str,
    active_job_id: str,
    repo: DatasetRepository,
    immediate_fault: bool,
) -> RepairWindowSuggestion:
    """Join active_job_schedules.csv to pick the lowest-disruption maintenance window."""
    if active_job_id == "IDLE_NO_JOB" or active_job_id not in repo.jobs_by_id:
        # Check if any upcoming job starts within 4 hours on this node
        ts_dt = datetime.strptime(timestamp_utc, "%Y-%m-%d %H:%M:%S")
        upcoming = []
        for job in repo.jobs_by_node.get(node_id, []):
            j_start = datetime.strptime(job["start_time_utc"], "%Y-%m-%d %H:%M:%S")
            j_end = datetime.strptime(job["end_time_utc"], "%Y-%m-%d %H:%M:%S")
            if j_start <= ts_dt <= j_end:
                upcoming.append(job)
        if not upcoming:
            win_end = (ts_dt + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
            return RepairWindowSuggestion(
                node_id=node_id,
                active_job_id="IDLE_NO_JOB",
                interruptible=True,
                recommended_window_start_utc=timestamp_utc,
                recommended_window_end_utc=win_end,
                disruption_risk="ZERO_DISRUPTION",
                plain_explanation=(
                    f"Node {node_id} is currently idle — repair can start right now ({timestamp_utc}) "
                    "with zero impact on any customer AI job."
                ),
            )
        job = upcoming[0]
    else:
        job = repo.jobs_by_id[active_job_id]

    interruptible = str(job["interruptible_flag"]).upper() == "YES"
    workload = str(job["workload_type"])
    sla_tier = str(job["sla_tier"])
    end_ts = str(job["end_time_utc"])
    chk_min = int(job["checkpoint_interval_min"])
    ts_dt = datetime.strptime(timestamp_utc, "%Y-%m-%d %H:%M:%S")

    if interruptible:
        next_chk = (ts_dt + timedelta(minutes=chk_min)).strftime("%Y-%m-%d %H:%M:%S")
        next_chk_end = (ts_dt + timedelta(minutes=chk_min + 90)).strftime("%Y-%m-%d %H:%M:%S")
        return RepairWindowSuggestion(
            node_id=node_id,
            active_job_id=job["job_id"],
            workload_type=workload,
            sla_tier=sla_tier,
            interruptible=True,
            recommended_window_start_utc=next_chk,
            recommended_window_end_utc=next_chk_end,
            disruption_risk="LOW_IMPACT_CHECKPOINT",
            plain_explanation=(
                f"Running interruptible {workload} ({job['job_id']}) — wait {chk_min} min for the next "
                f"automatic save-point at {next_chk}, then migrate & repair cleanly."
            ),
        )

    if immediate_fault:
        win_end = (ts_dt + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
        return RepairWindowSuggestion(
            node_id=node_id,
            active_job_id=job["job_id"],
            workload_type=workload,
            sla_tier=sla_tier,
            interruptible=False,
            recommended_window_start_utc=timestamp_utc,
            recommended_window_end_utc=win_end,
            disruption_risk="LOW_IMPACT_CHECKPOINT",
            plain_explanation=(
                f"Hardware fault is active during non-interruptible {sla_tier} job ({job['job_id']}); "
                f"cordon node immediately after fast {chk_min}-min emergency checkpoint."
            ),
        )

    end_dt = datetime.strptime(end_ts, "%Y-%m-%d %H:%M:%S")
    win_end = (end_dt + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    return RepairWindowSuggestion(
        node_id=node_id,
        active_job_id=job["job_id"],
        workload_type=workload,
        sla_tier=sla_tier,
        interruptible=False,
        recommended_window_start_utc=end_ts,
        recommended_window_end_utc=win_end,
        disruption_risk="PROTECTED_WAIT_FOR_END",
        plain_explanation=(
            f"Protected {sla_tier} {workload} ({job['job_id']}) is running — schedule preventative repair "
            f"right after job finishes at {end_ts} for zero interruption."
        ),
    )


def score_node_failure_batch(
    current_df: pd.DataFrame,
    history_df: pd.DataFrame,
    repo: DatasetRepository | None = None,
) -> list[NodeFailureScoreResult]:
    """Score a batch of node/GPU telemetry rows using ML models + deterministic guardrails."""
    repo = repo or get_dataset_repo()
    bundle, _ = ensure_models_loaded()

    # Compute rolling features strictly on history_df (which ends at current timestamp)
    feat_all = engineer_node_failure_features(history_df)
    current_ids = set(current_df["record_id"].tolist())
    feat_curr = feat_all[feat_all["record_id"].isin(current_ids)].copy()
    feat_curr = feat_curr.sort_values("node_id").reset_index(drop=True)

    X = feat_curr[FEATURE_COLUMNS]
    rt_probs = bundle["realtime_model"].predict_proba_positive(X)
    f72_probs = bundle["future_72h_model"].predict_proba_positive(X)
    rt_thresh = float(bundle["realtime_threshold"])
    f72_thresh = float(bundle["future_72h_threshold"])

    results: list[NodeFailureScoreResult] = []
    for idx, row_s in feat_curr.iterrows():
        row = row_s.to_dict()
        guardrail_reasons = enforce_node_guardrails(row)
        guardrail_triggered = len(guardrail_reasons) > 0

        rt_prob = float(rt_probs[idx])
        f72_prob = float(f72_probs[idx])

        if guardrail_triggered:
            rt_prob = max(rt_prob, 0.99)
            f72_prob = max(f72_prob, 0.99)
            rt_verdict = "FAIL"
            pred_72h = 1
        else:
            rt_verdict = "FAIL" if rt_prob >= rt_thresh else "PASS"
            pred_72h = 1 if (rt_verdict == "FAIL" or f72_prob >= f72_thresh) else 0

        is_lemon = "LEMON" in str(row["manufacturing_batch_id"]).upper() or int(row["part_age_days"]) < 65

        if rt_verdict == "FAIL":
            severity = "CRITICAL"
            if int(row["hbm_remapped_rows"]) >= 490 or int(row["xid_error_code"]) == 64:
                action = "RMA_Replace"
            elif int(row["xid_error_code"]) == 95:
                action = "Immediate_Reboot_Then_Triage"
            else:
                action = "Immediate_Cordon_Triage"
        elif pred_72h == 1 or f72_prob >= 0.55:
            severity = "WARNING"
            action = "Schedule_Preventative_Cordon"
        else:
            severity = "OK"
            action = "Keep_In_Production"

        repair_window = suggest_zero_disruption_repair_window(
            node_id=str(row["node_id"]),
            timestamp_utc=str(row["timestamp_utc"]),
            active_job_id=str(row["active_job_id"]),
            repo=repo,
            immediate_fault=(rt_verdict == "FAIL"),
        )

        narrative = build_node_failure_narrative(
            node_id=str(row["node_id"]),
            gpu_id=str(row["gpu_id"]),
            gpu_model=str(row["gpu_model"]),
            xid_code=int(row["xid_error_code"]),
            hbm_remapped=int(row["hbm_remapped_rows"]),
            pcie_replay=float(row["pcie_replay_per_min"]),
            nvlink_crc=int(row["nvlink_crc_flit_errors"]),
            ib_rate=int(row["ib_port_rate_gbps"]),
            future_72h_prob=f72_prob,
            realtime_fail=(rt_verdict == "FAIL"),
            is_lemon=is_lemon,
            part_age_days=int(row["part_age_days"]),
            guardrail_reasons=guardrail_reasons,
            recommended_action=action,
            repair_window_text=repair_window.plain_explanation,
        )

        metrics = compute_node_failure_metrics(
            row=row,
            rt_prob=rt_prob,
            f72_prob=f72_prob,
            guardrail_triggered=guardrail_triggered,
            repo=repo,
        )

        raw_telemetry = {
            "xid_error_code": int(row["xid_error_code"]),
            "xid_error_category": str(row["xid_error_category"]),
            "hbm_remapped_rows": int(row["hbm_remapped_rows"]),
            "row_remap_pending_flag": str(row["row_remap_pending_flag"]),
            "sram_dbe_count": int(row["sram_dbe_count"]),
            "pcie_replay_per_min": float(row["pcie_replay_per_min"]),
            "pcie_link_gen_width": str(row["pcie_link_gen_width"]),
            "nvlink_crc_flit_errors": int(row["nvlink_crc_flit_errors"]),
            "nvlink_active_links": int(row["nvlink_active_links"]),
            "ib_port_rate_gbps": int(row["ib_port_rate_gbps"]),
            "ib_symbol_errors_15m": int(row["ib_symbol_errors_15m"]),
            "gpu_temp_c": float(row["gpu_temp_c"]),
            "gpu_power_w": float(row["gpu_power_w"]),
            "gpu_utilization_pct": float(row["gpu_utilization_pct"]),
            "node_uptime_hours": float(row["node_uptime_hours"]),
            "hbm_remap_vel_24h": round(float(row["hbm_remap_vel_24h"]), 2),
            "composite_error_velocity": round(float(row["composite_error_velocity"]), 3),
            "clock_throttling_pct": metrics["clock_throttling_pct"],
            "ecc_xid_error_rate": metrics["ecc_xid_error_rate"],
            "nvlink_fabric_health_pct": metrics["nvlink_fabric_health_pct"],
        }

        results.append(
            NodeFailureScoreResult(
                record_id=str(row["record_id"]),
                timestamp_utc=str(row["timestamp_utc"]),
                region=str(row["region"]),
                cluster_id=str(row["cluster_id"]),
                node_id=str(row["node_id"]),
                gpu_id=str(row["gpu_id"]),
                gpu_model=str(row["gpu_model"]),
                part_age_days=int(row["part_age_days"]),
                manufacturing_batch_id=str(row["manufacturing_batch_id"]),
                is_lemon_batch=is_lemon,
                prior_repair_count=int(row["prior_repair_count"]),
                active_job_id=str(row["active_job_id"]),
                realtime_fault_prob=round(rt_prob, 4),
                future_72h_fault_prob=round(f72_prob, 4),
                predicted_realtime_verdict=rt_verdict,
                predicted_failure_within_72h=pred_72h,
                guardrail_triggered=guardrail_triggered,
                guardrail_reasons=guardrail_reasons,
                recommended_action=action,
                severity=severity,
                repair_window=repair_window,
                raw_telemetry=raw_telemetry,
                narrative=narrative,
                node_failure_risk_score=metrics["node_failure_risk_score"],
                clock_throttling_pct=metrics["clock_throttling_pct"],
                ecc_xid_error_rate=metrics["ecc_xid_error_rate"],
                nvlink_fabric_health_pct=metrics["nvlink_fabric_health_pct"],
                active_gpu_count=metrics["active_gpu_count"],
                node_gpu_count=metrics["node_gpu_count"],
                checkpoint_interval_min=metrics["checkpoint_interval_min"],
                hourly_gpu_rate_usd=metrics["hourly_gpu_rate_usd"],
                gpu_hours_at_risk=metrics["gpu_hours_at_risk"],
                estimated_revenue_at_risk_usd=metrics["estimated_revenue_at_risk_usd"],
                goodput_at_risk_pct=metrics["goodput_at_risk_pct"],
                severity_tier=metrics["severity_tier"],
                tile_hex=metrics["tile_hex"],
            )
        )

    return results


async def diagnose_node_with_llm(
    node: NodeFailureScoreResult,
    db: Any = None,
) -> NodeDiagnosticResponse:
    """Translate raw node telemetry into plain-language failure diagnosis & revenue impact."""
    ctx = {
        "node_id": node.node_id,
        "gpu_model": node.gpu_model,
        "node_failure_risk_score": node.node_failure_risk_score,
        "realtime_fault_prob": node.realtime_fault_prob,
        "future_72h_fault_prob": node.future_72h_fault_prob,
        "guardrail_reasons": node.guardrail_reasons,
        "active_job_id": node.active_job_id,
        "active_gpu_count": node.active_gpu_count,
        "checkpoint_interval_min": node.checkpoint_interval_min,
        "gpu_hours_at_risk": node.gpu_hours_at_risk,
        "raw_telemetry": node.raw_telemetry,
        "repair_window": node.repair_window.model_dump(),
    }
    parsed, cfg = await llm_chat_json(
        [
            {
                "role": "system",
                "content": (
                    "You are a GPU Reliability Architect. Explain why this node is at risk in plain, accurate English "
                    "citing ONLY the provided telemetry and GPU capacity numbers. Return JSON with keys: "
                    "'plain_diagnosis' (2 sentences), 'if_ignored_impact' (1-2 sentences covering checkpoint rollback & SLA uptime risk), "
                    "'recommended_hitl_action' (1 sentence)."
                ),
            },
            {"role": "user", "content": str(ctx)},
        ],
        temperature=0.2,
        max_tokens=700,
        timeout=12.0,
        db=db,
    )

    if parsed and parsed.get("plain_diagnosis"):
        plain_diag = str(parsed["plain_diagnosis"])
        ignored = str(parsed.get("if_ignored_impact") or node.narrative.why_it_matters)
        rec_action = str(parsed.get("recommended_hitl_action") or node.repair_window.plain_explanation)
        used_llm = True
    else:
        plain_diag = f"{node.narrative.plain_title}. {node.narrative.what_happened}"
        ignored = (
            f"If ignored during {node.active_job_id}, an unplanned crash puts {node.gpu_hours_at_risk:.1f} GPU-hours "
            f"({node.active_gpu_count} active GPUs) at risk across a {node.checkpoint_interval_min}-min "
            "checkpoint rollback window and potential SLA uptime impact."
        )
        rec_action = (
            f"Approve HITL Cordon & Drain ({node.recommended_action}) aligned with: "
            f"{node.repair_window.plain_explanation}"
        )
        used_llm = False

    return NodeDiagnosticResponse(
        node_id=node.node_id,
        node_failure_risk_score=node.node_failure_risk_score,
        estimated_revenue_at_risk_usd=node.estimated_revenue_at_risk_usd,
        gpu_hours_at_risk=node.gpu_hours_at_risk,
        plain_diagnosis=plain_diag,
        if_ignored_impact=ignored,
        recommended_hitl_action=rec_action,
        used_llm=used_llm,
        provider=cfg.provider,
        model=cfg.model,
    )
