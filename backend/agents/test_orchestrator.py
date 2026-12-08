"""Agent 3: Cluster Launchpad (Bring-Up Test Orchestrator & Persistent SQLite Quarantine)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from backend.core.database import QuarantineRecordModel
from backend.core.datasets import DatasetRepository, get_dataset_repo
from backend.core.plain_english import build_test_orchestration_narrative
from backend.core.schemas import PipelineStageStatus, TestOrchestrationResult

GPU_GENERATION_SPECS: dict[str, dict[str, float]] = {
    "H100_SXM5_80GB": {"nccl_target_busbw_gbps": 450.0, "target_sla_hours": 36.0},
    "H200_SXM_141GB": {"nccl_target_busbw_gbps": 450.0, "target_sla_hours": 36.0},
    "GB200_NVL72": {"nccl_target_busbw_gbps": 800.0, "target_sla_hours": 48.0},
}

MAX_TRANSIENT_RETRIES = 2
NCCL_PASS_PCT = 92.0
IB_FABRIC_REQUIRED_PCT = 100.0


def get_generation_nccl_target(
    gpu_model: str,
    node_id: str | None = None,
    repo: DatasetRepository | None = None,
) -> float:
    """Read target NCCL BusBW from topology baseline config for the node/GPU generation."""
    if repo is not None and node_id and node_id in repo.topology_by_node:
        return float(repo.topology_by_node[node_id]["nccl_target_busbw_gbps"])
    if gpu_model in GPU_GENERATION_SPECS:
        return float(GPU_GENERATION_SPECS[gpu_model]["nccl_target_busbw_gbps"])
    return 450.0


def evaluate_test_run(
    row: dict[str, Any],
    *,
    db: Session | None = None,
    repo: DatasetRepository | None = None,
    live_nf_verdict: str | None = None,
    live_pt_verdict: str | None = None,
) -> TestOrchestrationResult:
    """Enforce every Day-1 bring-up acceptance gate + retry + SQLite persistent quarantine."""
    repo = repo or get_dataset_repo()
    run_id = str(row["run_id"])
    node_id = str(row["node_id"])
    cluster_id = str(row["cluster_id"])
    gpu_model = str(row["gpu_model"])
    ts = str(row["timestamp_utc"])

    target_busbw = get_generation_nccl_target(gpu_model, node_id=node_id, repo=repo)
    actual_busbw = float(row["nccl_allreduce_busbw_gbps"])
    reported_eff = float(row["nccl_efficiency_pct"])
    computed_eff = round((actual_busbw / target_busbw) * 100.0, 2) if target_busbw > 0 else reported_eff
    nccl_eff = min(reported_eff, computed_eff) if actual_busbw > 0 else reported_eff

    ib_pct = float(row["ib_fabric_healthy_pct"])
    sdc_errors = int(row["burn_in_sdc_errors"])
    retry_count = int(row["retry_count"])
    repeat_flag = str(row["is_repeat_offender"]).upper() == "YES"

    fw_ok = str(row["firmware_version_match"]).upper() == "YES" and str(row["firmware_zap_status"]).upper() == "PASS"
    seatrial_ok = str(row["seatrial_passive_status"]).upper() == "PASS"
    dcgm_ok = str(row["dcgm_diag_result"]).upper() == "PASS"
    nccl_ok = nccl_eff >= NCCL_PASS_PCT
    ib_ok = ib_pct >= IB_FABRIC_REQUIRED_PCT  # Strict 100.0% gate (fabric-only failures MUST fail)
    burn_in_ok = sdc_errors == 0

    nf_verdict = live_nf_verdict or str(row["node_failure_agent_verdict"]).upper()
    pt_verdict = live_pt_verdict or str(row["power_thermal_agent_verdict"]).upper()
    subagents_ok = nf_verdict == "PASS" and pt_verdict == "PASS"

    # Check persistent quarantine state in SQLite across runs
    existing_q: QuarantineRecordModel | None = None
    if db is not None:
        existing_q = db.get(QuarantineRecordModel, node_id)

    already_quarantined = existing_q is not None and existing_q.status == "QUARANTINED"

    gate_failures: list[str] = []
    if not fw_ok:
        gate_failures.append("Firmware baseline mismatch or Zap failure")
    if not seatrial_ok:
        gate_failures.append("Seatrial passive hardware check failed")
    if not dcgm_ok:
        gate_failures.append(f"DCGM {row.get('dcgm_diag_level', 'L3/L4')} diagnostics failed")
    if not nccl_ok:
        gate_failures.append(f"NCCL AllReduce speed {nccl_eff:.1f}% < 92.0% target ({target_busbw:.0f} Gbps)")
    if not ib_ok:
        gate_failures.append(f"InfiniBand fabric health {ib_pct:.1f}% < 100.0% mandatory gate")
    if not burn_in_ok:
        gate_failures.append(f"24h burn-in caught {sdc_errors} Silent Data Corruption (SDC) errors")
    if nf_verdict != "PASS":
        gate_failures.append("Node Failure Watchdog (Agent 1) blocked node")
    if pt_verdict != "PASS":
        gate_failures.append("Power & Thermal Guardian (Agent 2) blocked rack/node")
    if already_quarantined:
        gate_failures.append(f"Persistent Quarantine Lock active ({existing_q.failure_streak}x prior failures)")

    # Repeat-offender check (retry >= 3 or dataset repeat flag or SQLite streak >= 3)
    prior_streak = existing_q.failure_streak if existing_q else 0
    is_repeat_offender = repeat_flag or retry_count > MAX_TRANSIENT_RETRIES or already_quarantined

    # Determine transient retry vs pass vs fail
    gates_all_clear = len(gate_failures) == 0 and not is_repeat_offender
    auto_retried = 1 <= retry_count <= MAX_TRANSIENT_RETRIES and not already_quarantined

    if gates_all_clear:
        predicted_verdict = "PASS"
        handoff_gate_status = "AWAITING_ENGINEER_HANDOFF_APPROVAL"
        next_state = "Promote_To_Production"
        quarantined_persisted = False
        cluster_held = False
    else:
        predicted_verdict = "FAIL"
        handoff_gate_status = "BLOCKED_FAIL"
        quarantined_persisted = is_repeat_offender or (prior_streak + 1 >= 3)
        cluster_held = not quarantined_persisted
        if quarantined_persisted:
            next_state = "Permanent_Quarantine_And_RMA"
        elif not ib_ok and nccl_ok and dcgm_ok:
            next_state = "Isolate_IB_Leaf_Switch_And_Retest"
        elif not nccl_ok:
            next_state = "Bisect_Slow_Pair_And_Inspect_IB"
        elif not fw_ok:
            next_state = "Fail_To_Debug_Firmware_Reimage"
        elif pt_verdict != "PASS":
            next_state = "Hold_In_Triage_Facility_Ticket"
        elif nf_verdict != "PASS":
            next_state = "Cordon_Failed_Nodes_And_Retest"
        else:
            next_state = "Move_To_Triage_RMA_Eval"

    # Persist repeat-offender quarantine or cluster-held triage state in SQLite
    if db is not None:
        now_utc = datetime.now(timezone.utc)
        if predicted_verdict == "FAIL":
            new_streak = (existing_q.failure_streak + 1) if existing_q else max(1, retry_count)
            new_total = (existing_q.total_failures + 1) if existing_q else 1
            persisted_status = (
                "QUARANTINED"
                if (quarantined_persisted or new_streak >= 3 or already_quarantined)
                else "CLUSTER_HELD"
            )
            quarantined_persisted = persisted_status == "QUARANTINED"
            cluster_held = persisted_status == "CLUSTER_HELD"
            reason_summary = "; ".join(gate_failures) or "Repeat offender threshold reached"
            plain_exp = (
                f"{node_id} was locked in persistent quarantine after {new_streak} failures ({reason_summary})."
                if persisted_status == "QUARANTINED"
                else f"{node_id} is holding {cluster_id} from customer handoff ({reason_summary})."
            )
            if existing_q is None:
                db.add(
                    QuarantineRecordModel(
                        node_id=node_id,
                        cluster_id=cluster_id,
                        gpu_model=gpu_model,
                        status=persisted_status,
                        failure_streak=new_streak,
                        total_failures=new_total,
                        reason=reason_summary,
                        plain_explanation=plain_exp,
                        first_seen_at=now_utc,
                        last_updated_at=now_utc,
                    )
                )
            else:
                # Never auto-clear a QUARANTINED node unless an engineer explicitly releases it
                if existing_q.status == "QUARANTINED":
                    persisted_status = "QUARANTINED"
                existing_q.cluster_id = cluster_id
                existing_q.gpu_model = gpu_model
                existing_q.status = persisted_status
                existing_q.failure_streak = new_streak
                existing_q.total_failures = new_total
                existing_q.reason = reason_summary
                existing_q.plain_explanation = plain_exp
                existing_q.last_updated_at = now_utc
        elif existing_q is not None and existing_q.status == "CLUSTER_HELD":
            # A previously held (non-quarantined) node passed all gates -> clear hold!
            existing_q.status = "CLEARED"
            existing_q.failure_streak = 0
            existing_q.reason = f"Cleared all launch gates on run {run_id}"
            existing_q.plain_explanation = f"{node_id} passed every launch test and was cleared for AI work."
            existing_q.last_updated_at = now_utc

    stages = [
        PipelineStageStatus(
            stage_id="firmware",
            label_simple="Firmware & Cabling",
            label_architect="Firmware & Zap Baseline",
            status="PASSED" if fw_ok else "FAILED",
            detail="Versions match & Zap PASS" if fw_ok else "Firmware mismatch / Zap FAIL",
        ),
        PipelineStageStatus(
            stage_id="seatrial",
            label_simple="Passive Check",
            label_architect="Day-1 Seatrial Passive",
            status="PASSED" if seatrial_ok else "FAILED",
            detail="Passive topology clean" if seatrial_ok else "Seatrial passive check failed",
        ),
        PipelineStageStatus(
            stage_id="dcgm",
            label_simple="GPU Stress Test",
            label_architect=f"DCGM {row.get('dcgm_diag_level', 'L3/L4')}",
            status=("RETRIED_PASSED" if (dcgm_ok and auto_retried) else ("PASSED" if dcgm_ok else "FAILED")),
            detail=f"DCGM {row.get('dcgm_diag_level', 'L3')} {row['dcgm_diag_result']}",
        ),
        PipelineStageStatus(
            stage_id="network",
            label_simple="Network Speed Test",
            label_architect="NCCL >=92% & IB 100%",
            status="PASSED" if (nccl_ok and ib_ok) else "FAILED",
            detail=f"NCCL {nccl_eff:.1f}% ({actual_busbw:.0f}/{target_busbw:.0f} Gbps) | IB {ib_pct:.1f}%",
        ),
        PipelineStageStatus(
            stage_id="burnin",
            label_simple="24h Burn-In",
            label_architect="24h Burn-In & SDC",
            status="PASSED" if burn_in_ok else "FAILED",
            detail=f"{row['burn_in_duration_hrs']}h | {sdc_errors} SDC errors",
        ),
        PipelineStageStatus(
            stage_id="ready",
            label_simple="Ready for AI!",
            label_architect="Cross-Agent & Handoff Gate",
            status="PASSED" if predicted_verdict == "PASS" else "BLOCKED",
            detail=handoff_gate_status,
        ),
    ]

    narrative = build_test_orchestration_narrative(
        run_id=run_id,
        cluster_id=cluster_id,
        node_id=node_id,
        gpu_model=gpu_model,
        nccl_pct=nccl_eff,
        ib_pct=ib_pct,
        sdc_errors=sdc_errors,
        retry_count=retry_count,
        auto_retried=auto_retried,
        quarantined=quarantined_persisted,
        passed=(predicted_verdict == "PASS"),
        gate_failures=gate_failures,
    )

    raw_telemetry = {
        "firmware_version_match": str(row["firmware_version_match"]),
        "firmware_zap_status": str(row["firmware_zap_status"]),
        "seatrial_passive_status": str(row["seatrial_passive_status"]),
        "dcgm_diag_level": str(row["dcgm_diag_level"]),
        "dcgm_diag_result": str(row["dcgm_diag_result"]),
        "nccl_allreduce_busbw_gbps": actual_busbw,
        "nccl_target_busbw_gbps": target_busbw,
        "nccl_efficiency_pct": nccl_eff,
        "ib_fabric_healthy_pct": ib_pct,
        "burn_in_duration_hrs": float(row["burn_in_duration_hrs"]),
        "burn_in_sdc_errors": sdc_errors,
        "failed_nodes_count": int(row["failed_nodes_count"]),
    }

    return TestOrchestrationResult(
        run_id=run_id,
        timestamp_utc=ts,
        region=str(row["region"]),
        cluster_id=cluster_id,
        node_id=node_id,
        gpu_id=str(row["gpu_id"]),
        gpu_model=gpu_model,
        nodes_tested=int(row["nodes_tested"]),
        total_gpus_tested=int(row["total_gpus_tested"]),
        lifecycle_stage=str(row["lifecycle_stage"]),
        nccl_allreduce_busbw_gbps=actual_busbw,
        nccl_target_busbw_gbps=target_busbw,
        nccl_efficiency_pct=nccl_eff,
        ib_fabric_healthy_pct=ib_pct,
        burn_in_sdc_errors=sdc_errors,
        retry_count=retry_count,
        auto_retried=auto_retried,
        is_repeat_offender=is_repeat_offender or quarantined_persisted,
        quarantined_persisted=quarantined_persisted,
        cluster_held=cluster_held,
        target_sla_hours=float(row["target_sla_hours"]),
        elapsed_bringup_hours=float(row["elapsed_bringup_hours"]),
        sla_status=str(row["sla_status"]),
        node_failure_agent_verdict=nf_verdict,  # type: ignore[arg-type]
        power_thermal_agent_verdict=pt_verdict,  # type: ignore[arg-type]
        predicted_cluster_verdict=predicted_verdict,  # type: ignore[arg-type]
        handoff_gate_status=handoff_gate_status,
        orchestration_next_state=next_state,
        gate_failures=gate_failures,
        stages=stages,
        raw_telemetry=raw_telemetry,
        narrative=narrative,
    )


def evaluate_test_batch(
    runs_df: pd.DataFrame,
    *,
    db: Session | None = None,
    repo: DatasetRepository | None = None,
    live_nf_by_node: dict[str, str] | None = None,
    live_pt_by_node: dict[str, str] | None = None,
) -> list[TestOrchestrationResult]:
    """Evaluate a batch of Day-1 cluster bring-up validation runs."""
    repo = repo or get_dataset_repo()
    results: list[TestOrchestrationResult] = []
    for row in runs_df.to_dict(orient="records"):
        nid = str(row["node_id"])
        # Cross-agent gating: if live Agent 1 or Agent 2 failed this node on the current tick, propagate!
        nf_v = row["node_failure_agent_verdict"]
        if live_nf_by_node and live_nf_by_node.get(nid) == "FAIL":
            nf_v = "FAIL"
        pt_v = row["power_thermal_agent_verdict"]
        if live_pt_by_node and live_pt_by_node.get(nid) == "FAIL":
            pt_v = "FAIL"
        results.append(
            evaluate_test_run(
                row,
                db=db,
                repo=repo,
                live_nf_verdict=str(nf_v),
                live_pt_verdict=str(pt_v),
            )
        )
    return results
