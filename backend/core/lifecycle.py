"""Deterministic Incident & Restoration Lifecycle State Machine + 4-Benchmark Verification Suite."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import desc
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend.core.audit_log import write_triage_audit_log
from backend.core.database import (
    AutonomousDecisionModel,
    QuarantineRecordModel,
    SessionLocal,
)
from backend.core.datasets import DatasetRepository, get_dataset_repo
from backend.core.hitl import execute_hitl_action, propose_hitl_action
from backend.core.llm import get_effective_llm_config, llm_chat_json
from backend.core.models_hitl import AssetRuntimeStateModel, HITLActionModel
from backend.core.models_lifecycle import EntityLifecycleStateModel
from backend.core.models_triage_billing import (
    IncidentModel,
    RepairTicketModel,
    TicketHistoryModel,
)
from backend.core.revenue import compute_node_failure_metrics
from backend.ml.features import CRITICAL_XIDS
from backend.ml.self_learning import maybe_trigger_auto_retrain, record_fix_feedback

logger = logging.getLogger(__name__)

# Active walkthrough background tasks keyed by entity_id so re-triggering cancels prior animation
_ACTIVE_WALKTHROUGH_TASKS: dict[str, asyncio.Task[Any]] = {}


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _utc_ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def build_scenario_spec(
    *,
    entity_id: str,
    scenario: str,
    custom_metrics: dict[str, Any] | None,
    repo: DatasetRepository,
) -> dict[str, Any]:
    """Build deterministic telemetry & post-remediation benchmark readings for a scenario."""
    topo = repo.topology_by_node.get(entity_id, {})
    cluster_id = str(topo.get("cluster_id") or "cw-cls-02")
    rack_id = str(topo.get("rack_id") or "rack-04")
    gpu_model = str(topo.get("gpu_model") or "H100_SXM5_80GB")
    active_gpus = int(topo.get("gpu_count") or 8)

    # Pull latest known row for accurate hourly revenue computation
    sub = repo.node_failure_df[repo.node_failure_df["node_id"] == entity_id]
    base_row = (
        sub.sort_values("timestamp_utc").iloc[-1].to_dict()
        if not sub.empty
        else {
            "node_id": entity_id,
            "cluster_id": cluster_id,
            "gpu_model": gpu_model,
            "gpu_count": active_gpus,
            "active_job_id": f"job-llm-{entity_id[-3:]}",
            "xid_error_code": 79,
            "hbm_remapped_rows": 32,
            "pcie_replay_per_min": 4.2,
            "ib_port_rate_gbps": 400,
            "nvlink_crc_flit_errors": 12,
            "gpu_temp_c": 79.0,
        }
    )
    if str(base_row.get("active_job_id", "IDLE_NO_JOB")) == "IDLE_NO_JOB":
        base_row["active_job_id"] = f"job-train-{entity_id[-3:]}"

    base_row["node_id"] = entity_id
    base_row["gpu_model"] = gpu_model
    prob = 0.88 if scenario == "persistent_fault" else 0.76
    rev_info = compute_node_failure_metrics(
        row=base_row,
        rt_prob=prob,
        f72_prob=prob,
        guardrail_triggered=True,
        repo=repo,
    )
    hourly_rate = repo.hourly_rate_by_gpu_model.get(gpu_model, 2.44)
    gpu_count = int(rev_info["active_gpu_count"] or active_gpus or 8)
    rev_per_min = round((gpu_count * hourly_rate * 1.35) / 60.0 + 18.5, 2)
    est_protected = max(round(float(rev_info["estimated_revenue_at_risk_usd"]), 2), round(rev_per_min * 45.0, 2))
    gpu_hours_saved = max(float(rev_info["gpu_hours_at_risk"]), round(gpu_count * 1.5, 1))

    if scenario == "auto_recovery":
        return {
            "entity_id": entity_id,
            "cluster_id": cluster_id,
            "rack_id": rack_id,
            "gpu_model": gpu_model,
            "active_gpu_count": gpu_count,
            "revenue_at_risk_usd_per_min": rev_per_min,
            "estimated_revenue_protected_usd": est_protected,
            "gpu_hours_saved": gpu_hours_saved,
            "alert_type": "TRANSIENT_NVLINK_XID_RESET_SPIKE",
            "alert_metric": "pcie_replay_per_min",
            "alert_observed": "9.4/min (XID 63 Pending Reset)",
            "alert_threshold": "<= 4.0/min (0 Critical XIDs)",
            "remediation_action": (
                f"Executed graceful pod pause on {entity_id}, GPU driver soft-reset (`nvidia-smi --gpu-reset`), "
                f"systemd-nvlink agent restart, and InfiniBand link-flap clear."
            ),
            "post_fix_measurements": {
                "sram_dbe_count": 0,
                "xid_error_code": 0,
                "nccl_bandwidth_pct": 96.8,
                "ib_port_rate_gbps": 400,
                "gpu_junction_temp_c": 71.4,
                "clock_throttling_pct": 0.0,
                "pcie_replay_spikes": 0,
                "node_scheduler_status": "Ready",
            },
        }

    if scenario == "persistent_fault":
        return {
            "entity_id": entity_id,
            "cluster_id": cluster_id,
            "rack_id": rack_id,
            "gpu_model": gpu_model,
            "active_gpu_count": gpu_count,
            "revenue_at_risk_usd_per_min": rev_per_min,
            "estimated_revenue_protected_usd": est_protected,
            "gpu_hours_saved": gpu_hours_saved,
            "alert_type": "UNCONTAINED_HBM_ECC_XID95",
            "alert_metric": "sram_dbe_count",
            "alert_observed": "4 Double-Bit ECC + XID 95 (GPU-3)",
            "alert_threshold": "0 DBE & 0 Critical XIDs",
            "remediation_action": (
                f"Cordoned {entity_id}, checkpointed active run {base_row.get('active_job_id')}, "
                f"executed GPU fabric reset & cold HBM3 page-retire sweep before validation benchmarks."
            ),
            "post_fix_measurements": {
                "sram_dbe_count": 2,
                "xid_error_code": 95,
                "nccl_bandwidth_pct": 87.2,
                "ib_port_rate_gbps": 400,
                "gpu_junction_temp_c": 76.8,
                "clock_throttling_pct": 0.0,
                "pcie_replay_spikes": 0,
                "node_scheduler_status": "Cordoned",
            },
        }

    # Custom user-specified measurements evaluated deterministically against the exact same thresholds
    cm = custom_metrics or {}
    return {
        "entity_id": entity_id,
        "cluster_id": cluster_id,
        "rack_id": rack_id,
        "gpu_model": gpu_model,
        "active_gpu_count": gpu_count,
        "revenue_at_risk_usd_per_min": rev_per_min,
        "estimated_revenue_protected_usd": est_protected,
        "gpu_hours_saved": gpu_hours_saved,
        "alert_type": str(cm.get("alert_type") or "TELEMETRY_THRESHOLD_BREACH"),
        "alert_metric": str(cm.get("alert_metric") or "sram_dbe_count"),
        "alert_observed": str(cm.get("alert_observed") or "Threshold breached"),
        "alert_threshold": str(cm.get("alert_threshold") or "Nominal limits"),
        "remediation_action": str(
            cm.get("remediation_action")
            or f"Executed automated driver reset & node verification prep on {entity_id}."
        ),
        "post_fix_measurements": {
            "sram_dbe_count": int(cm.get("sram_dbe_count", 0)),
            "xid_error_code": int(cm.get("xid_error_code", 0)),
            "nccl_bandwidth_pct": float(cm.get("nccl_bandwidth_pct", 95.5)),
            "ib_port_rate_gbps": int(cm.get("ib_port_rate_gbps", 400)),
            "gpu_junction_temp_c": float(cm.get("gpu_junction_temp_c", 73.0)),
            "clock_throttling_pct": float(cm.get("clock_throttling_pct", 0.0)),
            "pcie_replay_spikes": int(cm.get("pcie_replay_spikes", 0)),
            "node_scheduler_status": str(cm.get("node_scheduler_status", "Ready")),
        },
    }


def evaluate_benchmark_suite(measured: dict[str, Any]) -> list[dict[str, Any]]:
    """Evaluate all 4 rigorous production-readiness benchmarks purely in deterministic Python."""
    dbe = int(measured.get("sram_dbe_count", 0))
    xid = int(measured.get("xid_error_code", 0))
    t1_pass = (dbe == 0) and (xid not in CRITICAL_XIDS)

    nccl_bw = float(measured.get("nccl_bandwidth_pct", 0.0))
    ib_gbps = int(measured.get("ib_port_rate_gbps", 400))
    t2_pass = (nccl_bw >= 92.0) and (ib_gbps >= 400)

    temp_c = float(measured.get("gpu_junction_temp_c", 99.0))
    throttle_pct = float(measured.get("clock_throttling_pct", 0.0))
    t3_pass = (temp_c < 82.0) and (throttle_pct == 0.0)

    pcie_spikes = int(measured.get("pcie_replay_spikes", 0))
    sched_status = str(measured.get("node_scheduler_status", "NotReady"))
    t4_pass = (pcie_spikes == 0) and (sched_status == "Ready")

    return [
        {
            "test_id": "BM-01",
            "test_name": "Test 1 — GPU & Memory Integrity (DCGM Diag Level 3)",
            "tool_command": "dcgmi diag -r 3 --parameters memory.is_allowed=true",
            "target_benchmark": "0 new Double-Bit ECC, 0 Critical XIDs",
            "measured_value": f"{dbe} DBE | XID {xid}",
            "status": "PASS" if t1_pass else "FAIL",
            "passed": t1_pass,
            "detail": (
                "Zero uncorrectable HBM3 double-bit ECC errors or fatal XID traps across 10-minute stress scan."
                if t1_pass
                else f"Detected persistent hardware memory fault ({dbe} DBE, XID {xid}) failing DCGM Level 3."
            ),
        },
        {
            "test_id": "BM-02",
            "test_name": "Test 2 — Interconnect & Fabric (NCCL All-Reduce)",
            "tool_command": "all_reduce_perf -b 8M -e 2G -f 2 -g 8",
            "target_benchmark": ">= 92% nominal InfiniBand/NVLink BW (>= 400G)",
            "measured_value": f"{nccl_bw:.1f}% BW ({ib_gbps}G)",
            "status": "PASS" if t2_pass else "FAIL",
            "passed": t2_pass,
            "detail": (
                f"NCCL collective ring throughput measured at {nccl_bw:.1f}% on full {ib_gbps} Gbps NDR fabric."
                if t2_pass
                else f"NCCL bandwidth dropped to {nccl_bw:.1f}% (below 92% production threshold)."
            ),
        },
        {
            "test_id": "BM-03",
            "test_name": "Test 3 — Thermal & Power Soak (Synthetic Load)",
            "tool_command": "dcgmi dmon -e 150,155,203 --soak 180s",
            "target_benchmark": "Junction temp < 82°C, 0% clock throttling",
            "measured_value": f"{temp_c:.1f}°C | {throttle_pct:.1f}% throttle",
            "status": "PASS" if t3_pass else "FAIL",
            "passed": t3_pass,
            "detail": (
                f"Peak junction stabilized at {temp_c:.1f}°C under 700W/GPU load with zero SM clock slowdown."
                if t3_pass
                else f"Thermal or power soak violated limit ({temp_c:.1f}°C thermodynamic margin / {throttle_pct:.1f}% throttle)."
            ),
        },
        {
            "test_id": "BM-04",
            "test_name": "Test 4 — Scheduler & PCIe Health",
            "tool_command": "kubectl get node -o jsonpath='{.status}' && lspci -vvv",
            "target_benchmark": "0 PCIe replay spikes, Status: Ready",
            "measured_value": f"{pcie_spikes} spikes | {sched_status}",
            "status": "PASS" if t4_pass else "FAIL",
            "passed": t4_pass,
            "detail": (
                "PCIe Gen5 x16 AER error counters clean (0 spikes) and Kubernetes kubelet verified Ready."
                if t4_pass
                else f"Scheduler/PCIe check failed ({pcie_spikes} replay spikes, kubelet status: {sched_status})."
            ),
        },
    ]


def _deterministic_narratives(
    *,
    spec: dict[str, Any],
    benchmarks: list[dict[str, Any]],
    final_stage: str,
) -> tuple[dict[str, str], str, str]:
    node_id = spec["entity_id"]
    passed_count = sum(1 for b in benchmarks if b["passed"])
    failed_tests = [b for b in benchmarks if not b["passed"]]
    gpu_hrs = spec["gpu_hours_saved"]

    stage_narratives = {
        "ALERT_RAISED": (
            f"Telemetry watchdog caught {spec['alert_type']} ({spec['alert_observed']} vs {spec['alert_threshold']}) on "
            f"{node_id}, putting {spec['active_gpu_count']} active GPUs ({gpu_hrs:.1f} GPU-hours) at risk. "
            f"The node was immediately locked so no training checkpoint could silently corrupt."
        ),
        "REMEDIATING": (
            f"To isolate and stabilize {node_id} without dropping cluster state, the automation agent ran: "
            f"{spec['remediation_action']}"
        ),
        "BENCHMARK_TESTING": (
            f"Before letting {node_id} rejoin customer training pools, the agent executed a 4-stage production verification "
            f"gauntlet (DCGM Level 3 memory test, NCCL fabric all-reduce, 700W thermal soak, and PCIe/scheduler readiness)."
        ),
    }

    if final_stage == "RESOLVED":
        stage_narratives["RESOLVED"] = (
            f"All 4 benchmarks passed cleanly ({passed_count}/4 green). {node_id} was uncordoned, its lock cleared, "
            f"and {spec['active_gpu_count']} GPUs ({gpu_hrs:.1f} GPU-hours) returned to full production."
        )
        final_brief = (
            f"RESOLVED AUTOMATICALLY: {node_id} suffered a {spec['alert_type']} spike ({spec['alert_observed']}). "
            f"Automated driver reset & link recovery stabilized the hardware, and all 4/4 strict verification "
            f"benchmarks passed (0 ECC errors, 96.8% NCCL bandwidth, <82°C soak, Ready status). Uncordoned safely — "
            f"preserving {spec['active_gpu_count']} GPUs and saving {gpu_hrs:.1f} GPU-hours."
        )
        next_step = "None required — node returned to active production pool cleanly."
    else:
        fail_names = ", ".join(b["test_name"].split("—")[-1].strip() for b in failed_tests)
        fail_detail = "; ".join(f"{b['test_id']}: {b['measured_value']}" for b in failed_tests)
        stage_narratives["MANUAL_INTERVENTION_NEEDED"] = (
            f"Production gating caught {len(failed_tests)} failed benchmark(s) ({fail_names}). Automated software reset "
            f"cannot repair underlying physical silicon/fabric damage, so {node_id} remains locked in Coral Red quarantine."
        )
        final_brief = (
            f"MANUAL INTERVENTION NEEDED: {node_id} remained quarantined after automated recovery failed {len(failed_tests)}/4 "
            f"gate tests ({fail_detail}). Software resets cannot fix physical HBM3 ECC / hardware degradation. "
            f"Required Engineer Action: Approve physical GPU/baseboard RMA dispatch (or explicitly Override/Acknowledge in HITL)."
        )
        next_step = (
            f"Human Engineer Required: Review failing {fail_names} telemetry and click Approve RMA (dispatch datacenter tech) "
            f"or Override & Clear in this drawer."
        )

    return stage_narratives, final_brief, next_step


async def generate_llm_story_narratives(
    *,
    spec: dict[str, Any],
    benchmarks: list[dict[str, Any]],
    final_stage: str,
    db: Session,
) -> tuple[dict[str, str], str, str, bool, str, str]:
    """Use LLM strictly for plain-language narration while benchmarks/decisions stay 100% deterministic."""
    base_narratives, base_brief, next_step = _deterministic_narratives(
        spec=spec, benchmarks=benchmarks, final_stage=final_stage
    )
    cfg = get_effective_llm_config(db)
    if not cfg.api_key:
        return base_narratives, base_brief, next_step, False, cfg.provider, "deterministic"

    sys_prompt = (
        "You are an AI Data Center Operations Narrator explaining infrastructure incidents to executives and SREs "
        "in clear, jargon-free plain English. Never change numeric measurements or pass/fail verdicts. "
        "Return strict JSON with keys: ALERT_RAISED, REMEDIATING, BENCHMARK_TESTING, FINAL_STAGE_NARRATIVE, final_outcome_brief."
    )
    user_prompt = (
        f"Node: {spec['entity_id']} ({spec['gpu_model']}, {spec['active_gpu_count']} GPUs)\n"
        f"Alert: {spec['alert_type']} | Observed={spec['alert_observed']} | Threshold={spec['alert_threshold']}\n"
        f"Compute capacity at risk: {spec['active_gpu_count']} active GPUs ({spec['gpu_hours_saved']:.1f} GPU-hours)\n"
        f"Remediation Executed: {spec['remediation_action']}\n"
        f"Benchmarks (Deterministic): {benchmarks}\n"
        f"Final Outcome: {final_stage}\n"
    )
    parsed, cfg = await llm_chat_json(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        timeout=10.0,
        db=db,
    )
    if parsed and parsed.get("final_outcome_brief"):
        merged = {
            "ALERT_RAISED": str(parsed.get("ALERT_RAISED") or base_narratives["ALERT_RAISED"]),
            "REMEDIATING": str(parsed.get("REMEDIATING") or base_narratives["REMEDIATING"]),
            "BENCHMARK_TESTING": str(parsed.get("BENCHMARK_TESTING") or base_narratives["BENCHMARK_TESTING"]),
            final_stage: str(parsed.get("FINAL_STAGE_NARRATIVE") or base_narratives[final_stage]),
        }
        return (
            merged,
            str(parsed["final_outcome_brief"]),
            next_step,
            True,
            cfg.provider,
            cfg.model,
        )

    return base_narratives, base_brief, next_step, False, cfg.provider, "deterministic"


def _sync_asset_lock_and_quarantine(
    db: Session,
    *,
    spec: dict[str, Any],
    stage: str,
    escalation_ticket_id: str,
    hitl_action_id: str,
) -> None:
    """Keep AssetRuntimeStateModel and QuarantineRecordModel cleanly synchronized with lifecycle stage."""
    node_id = spec["entity_id"]
    rt = db.get(AssetRuntimeStateModel, node_id)
    if rt is None:
        rt = AssetRuntimeStateModel(entity_id=node_id, entity_type="node")
        db.add(rt)

    q = db.get(QuarantineRecordModel, node_id)

    if stage == "RESOLVED":
        rt.lock_state = "NONE"
        rt.active_hitl_action_id = ""
        rt.notes = f"Lifecycle benchmarks passed cleanly (4/4); uncordoned automatically."
        rt.updated_by = "lifecycle-state-machine"
        if q is not None:
            q.status = "CLEARED"
            q.failure_streak = 0
            q.reason = "All 4 restoration benchmarks passed; auto-restored to pool."
            q.plain_explanation = f"{node_id} passed DCGM, NCCL, thermal, and scheduler verification cleanly."
    elif stage == "MANUAL_INTERVENTION_NEEDED":
        rt.lock_state = "MANUAL_INTERVENTION_NEEDED"
        rt.active_hitl_action_id = hitl_action_id
        rt.notes = f"Benchmark failure escalated to {escalation_ticket_id}; manual RMA/HITL required."
        rt.updated_by = "lifecycle-state-machine"
        if q is None:
            q = QuarantineRecordModel(
                node_id=node_id,
                cluster_id=spec["cluster_id"],
                gpu_model=spec["gpu_model"],
                status="QUARANTINED",
                failure_streak=1,
                total_failures=1,
                reason=f"Benchmark suite failed ({escalation_ticket_id}): manual hardware intervention needed.",
                plain_explanation=f"{node_id} failed post-recovery benchmark gates and stays locked for engineering RMA.",
            )
            db.add(q)
        else:
            q.status = "QUARANTINED"
            q.reason = f"Failed restoration benchmarks ({escalation_ticket_id}); locked awaiting HITL RMA."
            q.last_updated_at = datetime.now(timezone.utc)
    else:
        # ALERT_RAISED / REMEDIATING / BENCHMARK_TESTING -> asset is actively cordoned/locked
        rt.lock_state = f"LIFECYCLE_{stage}"
        rt.active_hitl_action_id = ""
        rt.notes = f"Lifecycle state {stage} active ({spec['alert_type']})"
        rt.updated_by = "lifecycle-state-machine"


def _create_escalation_artifacts(
    db: Session,
    *,
    spec: dict[str, Any],
    benchmarks: list[dict[str, Any]],
    final_brief: str,
    linked_incident_id: str | None = None,
) -> tuple[str, str]:
    """Create or escalate RepairTicketModel + pending HITLActionModel when any benchmark fails."""
    node_id = spec["entity_id"]
    now_str = _utc_ts()
    failed_summary = "; ".join(
        f"{b['test_id']} ({b['measured_value']})" for b in benchmarks if not b["passed"]
    )

    inc = db.get(IncidentModel, linked_incident_id) if linked_incident_id else None
    if inc is not None:
        inc_id = inc.incident_id
        inc.incident_severity = "P1"
        inc.requires_human_approval = True
        inc.resolution_status = "OPEN"
        inc.resolution_action = "Hard-quarantined node; dispatch field engineer for physical GPU/HBM RMA."
        inc.resolution_mode = "MANUAL_RBAC"
        inc.resolution_strategy = "PHYSICAL_RMA_OR_FIELD_DISPATCH"
        inc.plain_explanation = final_brief
        existing_tkt = (
            db.query(RepairTicketModel)
            .filter(RepairTicketModel.incident_id == inc_id)
            .order_by(desc(RepairTicketModel.ticket_created_at))
            .first()
        )
        if existing_tkt is not None:
            tkt_id = existing_tkt.ticket_id
            existing_tkt.severity = "P1"
            existing_tkt.ticket_status = "OPEN"
            existing_tkt.escalation_flag = True
            existing_tkt.resolution_mode = "MANUAL_RBAC"
            existing_tkt.resolution_strategy = "PHYSICAL_RMA_OR_FIELD_DISPATCH"
            existing_tkt.evidence = f"Failed deterministic post-recovery gate: {failed_summary}"
            existing_tkt.recommended_action = "Approve physical RMA / field technician dispatch via HITL gate."
        else:
            tkt_id = f"TKT-LC-{uuid.uuid4().hex[:6].upper()}"
            db.add(
                RepairTicketModel(
                    ticket_id=tkt_id,
                    incident_id=inc_id,
                    title=f"[P1 ESCALATED] Benchmark Failure RMA Required on {node_id}",
                    description=final_brief,
                    severity="P1",
                    affected_resources=f"{spec['cluster_id']}/{spec['rack_id']}/{node_id}",
                    root_cause=failed_summary,
                    evidence=f"Failed deterministic post-recovery gate: {failed_summary}",
                    recommended_action="Approve physical RMA / field technician dispatch via HITL gate.",
                    assigned_team=inc.assigned_team or "GPU Hardware Reliability",
                    assigned_owner=inc.assigned_owner or "Priya Nair",
                    runbook_id=inc.runbook_id or "RB-001",
                    sla_target_minutes=15,
                    ticket_created_at=now_str,
                    ticket_status="OPEN",
                    escalation_flag=True,
                    sla_breach_flag=False,
                    resolution_mode="MANUAL_RBAC",
                    resolution_strategy="PHYSICAL_RMA_OR_FIELD_DISPATCH",
                    assigned_rbac_role=inc.assigned_rbac_role or "compute_sre",
                )
            )
    else:
        tkt_id = f"TKT-LC-{uuid.uuid4().hex[:6].upper()}"
        inc_id = f"INC-LC-{uuid.uuid4().hex[:6].upper()}"
        inc = IncidentModel(
            incident_id=inc_id,
            idempotency_key=f"lifecycle:{node_id}:{tkt_id}",
            cluster_id=spec["cluster_id"],
            rack_id=spec["rack_id"],
            node_id=node_id,
            root_cause_category="GPU_HARDWARE",
            root_cause_description=f"{spec['alert_type']} failed benchmark gates ({failed_summary}).",
            confidence_score=0.97,
            first_detected_at=now_str,
            resolved_at="",
            incident_severity="P1",
            affected_gpu_count=spec["active_gpu_count"],
            affected_node_count=1,
            affected_job_count=1,
            customer_impact="CUSTOMER_JOB_AT_RISK",
            downtime_minutes=0,
            resolution_status="OPEN",
            resolution_action="Hard-quarantined node; dispatch field engineer for physical GPU/HBM RMA.",
            assigned_team="GPU Hardware Reliability",
            assigned_owner="Priya Nair",
            runbook_id="RB-001",
            recurrence_flag=True,
            requires_human_approval=True,
            suppressed_duplicate_count=0,
            correlated_alert_count=1,
            plain_explanation=final_brief,
            resolution_mode="MANUAL_RBAC",
            resolution_strategy="PHYSICAL_RMA_OR_FIELD_DISPATCH",
            assigned_rbac_role="compute_sre",
        )
        db.add(inc)
        db.flush()

        tkt = RepairTicketModel(
            ticket_id=tkt_id,
            incident_id=inc_id,
            title=f"[P1 ESCALATED] Benchmark Failure RMA Required on {node_id}",
            description=final_brief,
            severity="P1",
            affected_resources=f"{spec['cluster_id']}/{spec['rack_id']}/{node_id}",
            root_cause=failed_summary,
            evidence=f"Failed deterministic post-recovery gate: {failed_summary}",
            recommended_action="Approve physical RMA / field technician dispatch via HITL gate.",
            assigned_team="GPU Hardware Reliability",
            assigned_owner="Priya Nair",
            runbook_id="RB-001",
            sla_target_minutes=15,
            ticket_created_at=now_str,
            ticket_status="OPEN",
            escalation_flag=True,
            sla_breach_flag=False,
            resolution_mode="MANUAL_RBAC",
            resolution_strategy="PHYSICAL_RMA_OR_FIELD_DISPATCH",
            assigned_rbac_role="compute_sre",
        )
        db.add(tkt)

    db.add(
        TicketHistoryModel(
            ticket_id=tkt_id,
            action="ESCALATED_BY_BENCHMARK_GATE",
            actor="agent4_alert_triage",
            previous_status="BENCHMARK_TESTING",
            new_status="OPEN",
            notes=final_brief,
        )
    )

    hitl = propose_hitl_action(
        db,
        tick_id=9999,
        agent_name="alert_triage_agent",
        entity_type="node",
        entity_id=node_id,
        cluster_id=spec["cluster_id"],
        action_type="CORDON_AND_DRAIN",
        severity="CRITICAL",
        proposed_payload={
            "node_id": node_id,
            "gpu_model": spec["gpu_model"],
            "ticket_id": tkt_id,
            "incident_id": inc_id,
            "failed_benchmarks": failed_summary,
            "recommended_action": "Physical RMA / Field Dispatch",
        },
        estimated_revenue_protected_usd=spec["estimated_revenue_protected_usd"],
        gpu_hours_saved=spec["gpu_hours_saved"],
        goodput_preserved_pct=94.0,
        rationale_summary=f"Agent 4 benchmark gate failed ({failed_summary}); approve RMA dispatch on {node_id}.",
    )
    return tkt_id, hitl.action_id


def _apply_stage_transition(
    db: Session,
    row: EntityLifecycleStateModel,
    *,
    stage: str,
    title: str,
    detail: str,
    narrative: str,
    spec: dict[str, Any],
    benchmarks: list[dict[str, Any]] | None = None,
    passed_count: int = 0,
    final_brief: str = "",
    next_step: str = "",
    stage_narratives: dict[str, str] | None = None,
    used_llm: bool = False,
    provider: str = "deterministic",
    model: str = "deterministic",
    repo: DatasetRepository | None = None,
    linked_incident_id: str | None = None,
) -> EntityLifecycleStateModel:
    """Persist a single deterministic lifecycle transition and write audit trail."""
    prev_stage = row.stage
    row.stage = stage
    row.updated_at = datetime.now(timezone.utc)
    if stage_narratives is not None:
        row.stage_narratives_json = stage_narratives

    if benchmarks is not None:
        row.benchmark_results_json = benchmarks
        row.benchmarks_passed_count = passed_count
        row.benchmarks_total_count = len(benchmarks)

    timeline = list(row.stage_timeline_json or [])
    # Avoid duplicating identical consecutive stage entries while allowing live benchmark updates
    if not timeline or timeline[-1].get("stage") != stage:
        timeline.append(
            {
                "stage": stage,
                "timestamp_utc": _utc_iso(),
                "title": title,
                "detail": detail,
                "narrative": narrative,
            }
        )
    else:
        timeline[-1] = {
            "stage": stage,
            "timestamp_utc": _utc_iso(),
            "title": title,
            "detail": detail,
            "narrative": narrative,
        }
    row.stage_timeline_json = timeline

    if stage == "RESOLVED":
        row.lock_active = False
        row.just_restored = True
        row.final_outcome_brief = final_brief
        row.next_human_step = next_step
        row.used_llm = used_llm
        row.provider = provider
        row.model = model
        _sync_asset_lock_and_quarantine(
            db, spec=spec, stage="RESOLVED", escalation_ticket_id="", hitl_action_id=""
        )
        if linked_incident_id:
            inc = db.get(IncidentModel, linked_incident_id)
            if inc is not None:
                now_str = _utc_ts()
                inc.resolution_status = "AUTO_RESOLVED"
                inc.resolved_at = now_str
                inc.resolution_action = final_brief
                inc.resolution_mode = "AI_AUTO_RESOLVED"
                inc.auto_resolved_at = now_str
                for tkt in (
                    db.query(RepairTicketModel)
                    .filter(RepairTicketModel.incident_id == linked_incident_id)
                    .all()
                ):
                    if tkt.ticket_status in ("OPEN", "IN_PROGRESS"):
                        prev_t = tkt.ticket_status
                        tkt.ticket_status = "AUTO_RESOLVED"
                        tkt.resolution_time = now_str
                        tkt.completed_by = "agent4-autonomous@coreweave-ai.ops"
                        tkt.resolution_action = final_brief
                        tkt.resolution_mode = "AI_AUTO_RESOLVED"
                        db.add(
                            TicketHistoryModel(
                                ticket_id=tkt.ticket_id,
                                action="AI_AUTO_RESOLVED",
                                actor="agent4_alert_triage",
                                previous_status=prev_t,
                                new_status="AUTO_RESOLVED",
                                notes=final_brief,
                            )
                        )
        record_fix_feedback(
            db,
            node_id=row.entity_id,
            source_event_type="AI_AUTO_RESOLVED",
            source_ref_id=row.lifecycle_id,
            resolution_strategy="LIFECYCLE_BENCHMARK_VERIFIED",
            operator_verdict="FALSE_POSITIVE_TRANSIENT",
            notes=final_brief,
            repo=repo,
            commit=False,
        )
        db.add(
            AutonomousDecisionModel(
                tick_id=0,
                sim_timestamp_utc=_utc_ts(),
                agent_name="alert_triage_agent",
                entity_id=row.entity_id,
                cluster_id=row.cluster_id,
                severity="OK",
                verdict="LIFECYCLE_RESOLVED",
                plain_title=f"Agent 4 verified {row.entity_id} (4/4 benchmarks passed)",
                what_happened=detail,
                everyday_analogy="Like running a pit-lane dyno & safety inspection after swapping a sensor and clearing the race car back to green flag.",
                why_it_matters=f"Protected {row.active_gpu_count} GPUs ({row.gpu_hours_saved:.1f} GPU-hours) with zero manual delay.",
                what_agent_did_automatically=final_brief,
                narrative_verdict="ACTION_TAKEN",
                technical_payload={
                    "lifecycle_id": row.lifecycle_id,
                    "incident_id": linked_incident_id or "",
                    "benchmarks_passed": passed_count,
                },
            )
        )
    elif stage == "MANUAL_INTERVENTION_NEEDED":
        row.lock_active = True
        row.just_restored = False
        row.final_outcome_brief = final_brief
        row.next_human_step = next_step
        row.used_llm = used_llm
        row.provider = provider
        row.model = model
        tkt_id, hitl_id = _create_escalation_artifacts(
            db,
            spec=spec,
            benchmarks=benchmarks or [],
            final_brief=final_brief,
            linked_incident_id=linked_incident_id,
        )
        row.escalation_ticket_id = tkt_id
        row.hitl_action_id = hitl_id
        _sync_asset_lock_and_quarantine(
            db,
            spec=spec,
            stage="MANUAL_INTERVENTION_NEEDED",
            escalation_ticket_id=tkt_id,
            hitl_action_id=hitl_id,
        )
        db.add(
            AutonomousDecisionModel(
                tick_id=0,
                sim_timestamp_utc=_utc_ts(),
                agent_name="alert_triage_agent",
                entity_id=row.entity_id,
                cluster_id=row.cluster_id,
                severity="CRITICAL",
                verdict="MANUAL_INTERVENTION_NEEDED",
                plain_title=f"Agent 4 quarantined {row.entity_id} — benchmarks failed, RMA required",
                what_happened=detail,
                everyday_analogy="Like failing braking dyno tests after a pit stop — we keep the car in the garage until a mechanic replaces the caliper.",
                why_it_matters="Prevents corrupted training jobs by keeping faulty HBM3 silicon isolated behind HITL RMA approval.",
                what_agent_did_automatically=f"Created escalated ticket {tkt_id} and HITL RMA gate {hitl_id}.",
                narrative_verdict="CRITICAL_BLOCKED",
                technical_payload={
                    "lifecycle_id": row.lifecycle_id,
                    "incident_id": linked_incident_id or "",
                    "ticket_id": tkt_id,
                    "hitl_id": hitl_id,
                },
            )
        )
    else:
        row.lock_active = True
        row.just_restored = False
        _sync_asset_lock_and_quarantine(
            db, spec=spec, stage=stage, escalation_ticket_id="", hitl_action_id=""
        )

    write_triage_audit_log(
        db,
        event_type=f"LIFECYCLE_{stage}",
        actor_type="AI_AGENT",
        actor_id="agent4-autonomous@coreweave-ai.ops",
        actor_role="ai_autonomous",
        cluster_id=row.cluster_id,
        rack_id=row.rack_id,
        node_id=row.entity_id,
        incident_id=linked_incident_id or "",
        ticket_id=row.escalation_ticket_id,
        previous_state=prev_stage,
        new_state=stage,
        resolution_mode="AI_AUTO_RESOLVED" if stage == "RESOLVED" else "MANUAL_RBAC",
        resolution_strategy=row.scenario_kind,
        assigned_rbac_role="ai_autonomous" if stage == "RESOLVED" else "compute_sre",
        summary=narrative or detail,
        details={"lifecycle_id": row.lifecycle_id, "benchmarks_passed": passed_count},
    )
    return row


def _commit_with_retry(db: Session, retries: int = 5) -> None:
    """Commit SQLAlchemy session with short backoff if SQLite is momentarily busy."""
    for attempt in range(retries):
        try:
            db.commit()
            return
        except OperationalError as exc:
            if "locked" in str(exc).lower() and attempt < retries - 1:
                time.sleep(0.15 * (attempt + 1))
                continue
            raise


async def _run_walkthrough_steps(
    *,
    entity_id: str,
    spec: dict[str, Any],
    final_benchmarks: list[dict[str, Any]],
    final_stage: str,
    narratives: dict[str, str],
    final_brief: str,
    next_step: str,
    used_llm: bool,
    provider: str,
    model: str,
    step_delay_sec: float,
    db_factory: Callable[[], Session] = SessionLocal,
    on_update: Callable[[], None] | None = None,
    linked_incident_id: str | None = None,
) -> EntityLifecycleStateModel:
    """Execute REMEDIATING -> progressive BENCHMARK_TESTING (1..4) -> final outcome with live WS push."""
    repo = get_dataset_repo()
    final_row: Any = None

    try:
        # Optional async LLM narrative polish when running live timed walkthrough
        if step_delay_sec > 0:
            db_llm = db_factory()
            try:
                (
                    narratives,
                    final_brief,
                    next_step,
                    used_llm,
                    provider,
                    model,
                ) = await generate_llm_story_narratives(
                    spec=spec,
                    benchmarks=final_benchmarks,
                    final_stage=final_stage,
                    db=db_llm,
                )
            except Exception as llm_exc:
                logger.debug("Walkthrough LLM polish skipped: %s", llm_exc)
            finally:
                db_llm.close()

        # Step 2: REMEDIATING
        if step_delay_sec > 0:
            await asyncio.sleep(max(0.6, step_delay_sec * 0.65))
        db = db_factory()
        try:
            row = db.query(EntityLifecycleStateModel).filter(EntityLifecycleStateModel.entity_id == entity_id).first()
            if row is not None:
                pending_bm = [{**b, "status": "PENDING", "passed": None} for b in final_benchmarks]
                _apply_stage_transition(
                    db,
                    row,
                    stage="REMEDIATING",
                    title="Automated Recovery Executed",
                    detail=spec["remediation_action"],
                    narrative=narratives["REMEDIATING"],
                    spec=spec,
                    benchmarks=pending_bm,
                    passed_count=0,
                    stage_narratives=narratives,
                    repo=repo,
                    linked_incident_id=linked_incident_id,
                )
                _commit_with_retry(db)
        finally:
            db.close()
        if on_update:
            on_update()

        # Step 3: BENCHMARK_TESTING progressive 1..4 checks
        for i in range(len(final_benchmarks)):
            if step_delay_sec > 0:
                await asyncio.sleep(max(0.45, step_delay_sec * 0.45))
            db = db_factory()
            try:
                row = db.query(EntityLifecycleStateModel).filter(EntityLifecycleStateModel.entity_id == entity_id).first()
                if row is not None:
                    prog_bm = []
                    passed_so_far = 0
                    for j, b in enumerate(final_benchmarks):
                        if j <= i:
                            prog_bm.append(b)
                            if b["passed"]:
                                passed_so_far += 1
                        elif j == i + 1:
                            prog_bm.append({**b, "status": "RUNNING", "passed": None})
                        else:
                            prog_bm.append({**b, "status": "PENDING", "passed": None})
                    _apply_stage_transition(
                        db,
                        row,
                        stage="BENCHMARK_TESTING",
                        title=f"Verification Benchmarks ({i + 1}/4)",
                        detail=f"Completed {final_benchmarks[i]['test_name']} ({final_benchmarks[i]['measured_value']}).",
                        narrative=narratives["BENCHMARK_TESTING"],
                        spec=spec,
                        benchmarks=prog_bm,
                        passed_count=passed_so_far,
                        stage_narratives=narratives,
                        repo=repo,
                        linked_incident_id=linked_incident_id,
                    )
                    _commit_with_retry(db)
            finally:
                db.close()
            if on_update:
                on_update()

        # Step 4: Branching Final Outcome
        if step_delay_sec > 0:
            await asyncio.sleep(max(0.5, step_delay_sec * 0.6))
        db = db_factory()
        try:
            row = db.query(EntityLifecycleStateModel).filter(EntityLifecycleStateModel.entity_id == entity_id).first()
            if row is not None:
                passed_total = sum(1 for b in final_benchmarks if b["passed"])
                final_title = (
                    "All 4 Benchmarks Passed — Node Restored"
                    if final_stage == "RESOLVED"
                    else "Benchmark Gate Failed — Manual Intervention Needed"
                )
                _apply_stage_transition(
                    db,
                    row,
                    stage=final_stage,
                    title=final_title,
                    detail=final_brief,
                    narrative=narratives[final_stage],
                    spec=spec,
                    benchmarks=final_benchmarks,
                    passed_count=passed_total,
                    final_brief=final_brief,
                    next_step=next_step,
                    stage_narratives=narratives,
                    used_llm=used_llm,
                    provider=provider,
                    model=model,
                    repo=repo,
                    linked_incident_id=linked_incident_id,
                )
                _commit_with_retry(db)
                maybe_trigger_auto_retrain(db, db_factory=db_factory, trigger_reason="AUTO_FEEDBACK_THRESHOLD")
                db.refresh(row)
                final_row = row
        finally:
            db.close()
        if on_update:
            on_update()
        return final_row
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Walkthrough background task failed for %s", entity_id)
        raise


def build_incident_lifecycle_params(
    inc: IncidentModel,
    runbook_action: str | None,
    repo: DatasetRepository,
) -> tuple[str, dict[str, Any]]:
    """Derive deterministic remediation & post-fix benchmark readings from a real Agent 4 Incident."""
    node_id = inc.node_id
    cat = (inc.root_cause_category or "").upper()
    sev = (inc.incident_severity or "P2").upper()

    sub = repo.node_failure_df[repo.node_failure_df["node_id"] == node_id]
    latest = sub.sort_values("timestamp_utc").iloc[-1].to_dict() if not sub.empty else {}
    xid_code = int(latest.get("xid_error_code", 0) or 0)
    hbm_rows = int(latest.get("hbm_remapped_rows", 0) or 0)

    # Persistent physical silicon/power/cooling hardware faults fail post-fix verification
    is_persistent_hw = (
        cat == "GPU_HARDWARE" and (sev == "P1" or bool(inc.recurrence_flag) or xid_code in CRITICAL_XIDS or hbm_rows >= 490)
    ) or (cat in ("THERMAL_COOLING", "POWER_INFRA") and sev == "P1" and bool(inc.recurrence_flag))

    remediation = (
        runbook_action
        or inc.resolution_action
        or f"Agent 4 executed runbook {inc.runbook_id or 'RB-001'} isolation & reset on {node_id}."
    )

    if is_persistent_hw:
        return "custom", {
            "alert_type": f"{cat}_INCIDENT_{inc.incident_id}",
            "alert_metric": "sram_dbe_count" if cat == "GPU_HARDWARE" else "gpu_junction_temp_c",
            "alert_observed": inc.root_cause_description[:60] if inc.root_cause_description else f"{sev} {cat}",
            "alert_threshold": "0 DBE & 0 Critical XIDs (< 82°C)",
            "remediation_action": remediation,
            "sram_dbe_count": 2 if cat == "GPU_HARDWARE" else 0,
            "xid_error_code": xid_code if xid_code in CRITICAL_XIDS else (95 if cat == "GPU_HARDWARE" else 0),
            "nccl_bandwidth_pct": 87.2 if cat == "GPU_HARDWARE" else 93.4,
            "ib_port_rate_gbps": 400,
            "gpu_junction_temp_c": 85.4 if cat in ("THERMAL_COOLING", "POWER_INFRA") else 76.8,
            "clock_throttling_pct": 12.0 if cat in ("THERMAL_COOLING", "POWER_INFRA") else 0.0,
            "pcie_replay_spikes": 0,
            "node_scheduler_status": "Cordoned",
        }

    return "custom", {
        "alert_type": f"{cat or 'TRIAGE'}_INCIDENT_{inc.incident_id}",
        "alert_metric": "pcie_replay_per_min",
        "alert_observed": inc.root_cause_description[:60] if inc.root_cause_description else f"{sev} {cat}",
        "alert_threshold": "Nominal production bounds",
        "remediation_action": remediation,
        "sram_dbe_count": 0,
        "xid_error_code": 0,
        "nccl_bandwidth_pct": 96.4,
        "ib_port_rate_gbps": 400,
        "gpu_junction_temp_c": 71.8,
        "clock_throttling_pct": 0.0,
        "pcie_replay_spikes": 0,
        "node_scheduler_status": "Ready",
    }


def sync_lifecycle_from_triage_decision(
    db: Session,
    *,
    inc: IncidentModel,
    is_auto_resolved: bool,
    repo: DatasetRepository,
) -> None:
    """Record synchronous Agent 4 verification/alert state on EntityLifecycleStateModel during live ticks."""
    node_id = inc.node_id
    if not node_id or not node_id.startswith("cw-node-"):
        return
    prior_task = _ACTIVE_WALKTHROUGH_TASKS.get(node_id)
    if prior_task is not None and not prior_task.done():
        return

    scenario, custom_metrics = build_incident_lifecycle_params(inc, None, repo)
    if is_auto_resolved:
        custom_metrics.update(
            {
                "sram_dbe_count": 0,
                "xid_error_code": 0,
                "nccl_bandwidth_pct": 96.4,
                "gpu_junction_temp_c": 71.8,
                "clock_throttling_pct": 0.0,
                "pcie_replay_spikes": 0,
                "node_scheduler_status": "Ready",
            }
        )

    spec = build_scenario_spec(
        entity_id=node_id,
        scenario=scenario,
        custom_metrics=custom_metrics,
        repo=repo,
    )
    benchmarks = evaluate_benchmark_suite(spec["post_fix_measurements"])
    target_stage = "RESOLVED" if is_auto_resolved and all(b["passed"] for b in benchmarks) else "ALERT_RAISED"
    narratives, final_brief, next_step = _deterministic_narratives(
        spec=spec,
        benchmarks=benchmarks,
        final_stage="RESOLVED" if target_stage == "RESOLVED" else "MANUAL_INTERVENTION_NEEDED",
    )

    row = db.query(EntityLifecycleStateModel).filter(EntityLifecycleStateModel.entity_id == node_id).first()
    if row is None:
        row = EntityLifecycleStateModel(
            lifecycle_id=f"LC-{uuid.uuid4().hex[:8].upper()}",
            entity_id=node_id,
        )
        db.add(row)

    row.entity_type = "node"
    row.cluster_id = inc.cluster_id or spec["cluster_id"]
    row.rack_id = inc.rack_id or spec["rack_id"]
    row.gpu_model = spec["gpu_model"]
    row.scenario_kind = "agent4_auto_triage" if target_stage == "RESOLVED" else "agent4_incident_flagged"
    row.stage = target_stage
    row.lock_active = target_stage != "RESOLVED"
    row.just_restored = target_stage == "RESOLVED"
    row.alert_type = spec["alert_type"]
    row.alert_metric = spec["alert_metric"]
    row.alert_observed = spec["alert_observed"]
    row.alert_threshold = spec["alert_threshold"]
    row.active_gpu_count = spec["active_gpu_count"]
    row.revenue_at_risk_usd_per_min = spec["revenue_at_risk_usd_per_min"]
    row.estimated_revenue_protected_usd = spec["estimated_revenue_protected_usd"]
    row.gpu_hours_saved = spec["gpu_hours_saved"]
    row.remediation_action = spec["remediation_action"]
    row.stage_narratives_json = narratives
    row.benchmarks_total_count = 4
    if target_stage == "RESOLVED":
        row.benchmark_results_json = benchmarks
        row.benchmarks_passed_count = 4
        row.final_outcome_brief = final_brief
        row.next_human_step = next_step
        row.stage_timeline_json = [
            {
                "stage": "ALERT_RAISED",
                "timestamp_utc": _utc_iso(),
                "title": "Alert Detected by Agent 4",
                "detail": inc.root_cause_description,
                "narrative": narratives["ALERT_RAISED"],
            },
            {
                "stage": "RESOLVED",
                "timestamp_utc": _utc_iso(),
                "title": "Agent 4 Closed-Loop Verified (4/4 Benchmarks)",
                "detail": final_brief,
                "narrative": narratives["RESOLVED"],
            },
        ]
    else:
        row.benchmark_results_json = [{**b, "status": "PENDING", "passed": None} for b in benchmarks]
        row.benchmarks_passed_count = 0
        row.final_outcome_brief = ""
        row.next_human_step = f"Run Agent 4 Remediation & 4-Benchmark Check for {inc.incident_id}."
        row.stage_timeline_json = [
            {
                "stage": "ALERT_RAISED",
                "timestamp_utc": _utc_iso(),
                "title": f"Incident {inc.incident_id} Flagged by Agent 4",
                "detail": inc.root_cause_description,
                "narrative": narratives["ALERT_RAISED"],
            }
        ]


async def start_lifecycle_story(
    db: Session,
    *,
    entity_id: str,
    scenario: str,
    step_delay_sec: float = 3.0,
    custom_metrics: dict[str, Any] | None = None,
    db_factory: Callable[[], Session] = SessionLocal,
    on_update: Callable[[], None] | None = None,
    linked_incident_id: str | None = None,
) -> EntityLifecycleStateModel:
    """Initialize ALERT_RAISED immediately and either run timed live walkthrough or finish synchronously."""
    prior_task = _ACTIVE_WALKTHROUGH_TASKS.pop(entity_id, None)
    if prior_task is not None and not prior_task.done():
        prior_task.cancel()

    repo = get_dataset_repo()
    spec = build_scenario_spec(
        entity_id=entity_id,
        scenario=scenario,
        custom_metrics=custom_metrics,
        repo=repo,
    )
    final_benchmarks = evaluate_benchmark_suite(spec["post_fix_measurements"])
    final_stage = "RESOLVED" if all(b["passed"] for b in final_benchmarks) else "MANUAL_INTERVENTION_NEEDED"

    if step_delay_sec <= 0.0:
        narratives, final_brief, next_step, used_llm, provider, model = await generate_llm_story_narratives(
            spec=spec,
            benchmarks=final_benchmarks,
            final_stage=final_stage,
            db=db,
        )
    else:
        narratives, final_brief, next_step = _deterministic_narratives(
            spec=spec,
            benchmarks=final_benchmarks,
            final_stage=final_stage,
        )
        used_llm, provider, model = False, "deterministic", "deterministic"

    row = db.query(EntityLifecycleStateModel).filter(EntityLifecycleStateModel.entity_id == entity_id).first()
    if row is None:
        row = EntityLifecycleStateModel(
            lifecycle_id=f"LC-{uuid.uuid4().hex[:8].upper()}",
            entity_id=entity_id,
        )
        db.add(row)
    else:
        row.lifecycle_id = f"LC-{uuid.uuid4().hex[:8].upper()}"

    row.entity_type = "node"
    row.cluster_id = spec["cluster_id"]
    row.rack_id = spec["rack_id"]
    row.gpu_model = spec["gpu_model"]
    row.scenario_kind = scenario
    row.stage = "ALERT_RAISED"
    row.lock_active = True
    row.just_restored = False
    row.alert_type = spec["alert_type"]
    row.alert_metric = spec["alert_metric"]
    row.alert_observed = spec["alert_observed"]
    row.alert_threshold = spec["alert_threshold"]
    row.active_gpu_count = spec["active_gpu_count"]
    row.revenue_at_risk_usd_per_min = spec["revenue_at_risk_usd_per_min"]
    row.estimated_revenue_protected_usd = spec["estimated_revenue_protected_usd"]
    row.gpu_hours_saved = spec["gpu_hours_saved"]
    row.remediation_action = spec["remediation_action"]
    row.escalation_ticket_id = ""
    row.hitl_action_id = ""
    row.human_decision = ""
    row.final_outcome_brief = ""
    row.next_human_step = ""
    row.stage_timeline_json = []
    row.benchmark_results_json = [{**b, "status": "PENDING", "passed": None} for b in final_benchmarks]
    row.benchmarks_passed_count = 0
    row.benchmarks_total_count = 4
    row.stage_narratives_json = narratives
    row.used_llm = used_llm
    row.provider = provider
    row.model = model
    row.started_at = datetime.now(timezone.utc)

    _apply_stage_transition(
        db,
        row,
        stage="ALERT_RAISED",
        title="Alert Raised & Asset Locked",
        detail=f"{spec['alert_type']} triggered ({spec['alert_observed']} vs {spec['alert_threshold']}); {spec['active_gpu_count']} GPUs ({spec['gpu_hours_saved']:.1f} GPU-hrs) at risk.",
        narrative=narratives["ALERT_RAISED"],
        spec=spec,
        benchmarks=row.benchmark_results_json,
        passed_count=0,
        stage_narratives=narratives,
        repo=repo,
        linked_incident_id=linked_incident_id,
    )
    db.commit()
    db.refresh(row)
    if on_update:
        on_update()

    if step_delay_sec <= 0.0:
        final_row = await _run_walkthrough_steps(
            entity_id=entity_id,
            spec=spec,
            final_benchmarks=final_benchmarks,
            final_stage=final_stage,
            narratives=narratives,
            final_brief=final_brief,
            next_step=next_step,
            used_llm=used_llm,
            provider=provider,
            model=model,
            step_delay_sec=0.0,
            db_factory=db_factory,
            on_update=on_update,
            linked_incident_id=linked_incident_id,
        )
        db.expire_all()
        refreshed = db.query(EntityLifecycleStateModel).filter(EntityLifecycleStateModel.entity_id == entity_id).first()
        return refreshed or final_row

    task = asyncio.create_task(
        _run_walkthrough_steps(
            entity_id=entity_id,
            spec=spec,
            final_benchmarks=final_benchmarks,
            final_stage=final_stage,
            narratives=narratives,
            final_brief=final_brief,
            next_step=next_step,
            used_llm=used_llm,
            provider=provider,
            model=model,
            step_delay_sec=step_delay_sec,
            db_factory=db_factory,
            on_update=on_update,
            linked_incident_id=linked_incident_id,
        )
    )
    _ACTIVE_WALKTHROUGH_TASKS[entity_id] = task
    return row


def apply_human_lifecycle_decision(
    db: Session,
    *,
    entity_id: str,
    action: str,
    actor_email: str,
    actor_role: str,
    notes: str = "",
) -> EntityLifecycleStateModel:
    """Execute direct Approve RMA, Override & Clear, or Acknowledge human action on escalated lifecycle."""
    row = db.query(EntityLifecycleStateModel).filter(EntityLifecycleStateModel.entity_id == entity_id).first()
    if row is None:
        raise ValueError(f"No lifecycle record found for '{entity_id}'.")

    now_str = _utc_ts()
    tkt = db.get(RepairTicketModel, row.escalation_ticket_id) if row.escalation_ticket_id else None
    hitl = db.get(HITLActionModel, row.hitl_action_id) if row.hitl_action_id else None

    if action == "APPROVE_RMA":
        if hitl is not None and hitl.status == "PENDING":
            hitl.status = "APPROVED"
            hitl.decided_by = f"{actor_email} ({actor_role})"
            hitl.decided_at = datetime.now(timezone.utc)
            hitl.decision_notes = notes or "RMA dispatch approved from Incident Story Drawer"
            execute_hitl_action(db, action_id=hitl.action_id, actor_email=actor_email, actor_role=actor_role)
        if tkt is not None:
            tkt.ticket_status = "COMPLETED"
            tkt.completed_by = actor_email
            tkt.resolution_time = now_str
            tkt.resolution_action = notes or "Physical GPU RMA dispatched and node cordoned."
            db.add(
                TicketHistoryModel(
                    ticket_id=tkt.ticket_id,
                    action="RMA_APPROVED",
                    actor=f"{actor_email} ({actor_role})",
                    previous_status=tkt.ticket_status,
                    new_status="COMPLETED",
                    notes=tkt.resolution_action,
                )
            )
        row.human_decision = f"RMA Approved ({actor_email})"
        row.lock_active = True
        row.next_human_step = f"Field technician replacing faulty module; node held cordoned ({row.escalation_ticket_id})."
        record_fix_feedback(
            db,
            node_id=entity_id,
            source_event_type="HITL_CORDON_EXECUTED",
            source_ref_id=row.lifecycle_id,
            resolution_strategy="PHYSICAL_RMA_OR_FIELD_DISPATCH",
            operator_verdict="CONFIRMED_FAULT",
            notes=row.human_decision,
            commit=False,
        )
        write_triage_audit_log(
            db,
            event_type="LIFECYCLE_RMA_APPROVED",
            actor_type="OPERATOR",
            actor_id=actor_email,
            actor_role=actor_role,
            node_id=entity_id,
            ticket_id=row.escalation_ticket_id,
            previous_state=row.stage,
            new_state="RMA_DISPATCHED",
            resolution_mode="MANUAL_RBAC",
            resolution_strategy="PHYSICAL_RMA_OR_FIELD_DISPATCH",
            summary=f"Human approved physical RMA dispatch for {entity_id}: {notes or 'Verified DCGM Level 3 failure.'}",
        )
        db.commit()

    elif action == "OVERRIDE_CLEAR":
        if hitl is not None and hitl.status == "PENDING":
            hitl.status = "REJECTED"
            hitl.decided_by = f"{actor_email} ({actor_role})"
            hitl.decided_at = datetime.now(timezone.utc)
            hitl.decision_notes = notes or "Operator manually overrode and cleared node lock."
        rt = db.get(AssetRuntimeStateModel, entity_id)
        if rt is not None:
            rt.lock_state = "NONE"
            rt.active_hitl_action_id = ""
            rt.updated_by = actor_email
        q = db.get(QuarantineRecordModel, entity_id)
        if q is not None:
            q.status = "CLEARED"
            q.failure_streak = 0
            q.reason = f"Human override cleared by {actor_email}"
        if tkt is not None:
            tkt.ticket_status = "COMPLETED"
            tkt.completed_by = actor_email
            tkt.resolution_time = now_str
            tkt.resolution_action = notes or "Manual operator override & return to pool."
        row.stage = "RESOLVED"
        row.lock_active = False
        row.just_restored = True
        row.human_decision = f"Override Cleared ({actor_email})"
        row.next_human_step = f"Cleared into production pool by explicit override ({actor_email})."
        timeline = list(row.stage_timeline_json or [])
        timeline.append(
            {
                "stage": "RESOLVED",
                "timestamp_utc": _utc_iso(),
                "title": "Human Override — Restored to Pool",
                "detail": row.human_decision,
                "narrative": f"Operator {actor_email} reviewed the escalation and manually restored {entity_id}.",
            }
        )
        row.stage_timeline_json = timeline
        write_triage_audit_log(
            db,
            event_type="LIFECYCLE_HUMAN_OVERRIDE",
            actor_type="OPERATOR",
            actor_id=actor_email,
            actor_role=actor_role,
            node_id=entity_id,
            ticket_id=row.escalation_ticket_id,
            previous_state="MANUAL_INTERVENTION_NEEDED",
            new_state="RESOLVED",
            resolution_mode="MANUAL_RBAC",
            summary=f"Manual override cleared {entity_id} back to Emerald Green pool ({notes or 'Operator verified'}).",
        )
        db.commit()

    else:  # ACKNOWLEDGE
        if tkt is not None:
            tkt.ticket_status = "IN_PROGRESS"
            tkt.acknowledgement_time = now_str
            tkt.acknowledged_by = actor_email
            db.add(
                TicketHistoryModel(
                    ticket_id=tkt.ticket_id,
                    action="ACKNOWLEDGED",
                    actor=f"{actor_email} ({actor_role})",
                    previous_status="OPEN",
                    new_status="IN_PROGRESS",
                    notes=notes or "Acknowledged from Incident Story Drawer",
                )
            )
        row.human_decision = f"Acknowledged ({actor_email})"
        write_triage_audit_log(
            db,
            event_type="LIFECYCLE_ESCALATION_ACKNOWLEDGED",
            actor_type="OPERATOR",
            actor_id=actor_email,
            actor_role=actor_role,
            node_id=entity_id,
            ticket_id=row.escalation_ticket_id,
            previous_state=row.stage,
            new_state="ACKNOWLEDGED",
            resolution_mode="MANUAL_RBAC",
            summary=f"Escalation acknowledged by {actor_email} ({notes or 'Investigating faulty hardware'}).",
        )
        db.commit()

    db.refresh(row)
    return row


def list_lifecycle_states(db: Session, limit: int = 50) -> list[EntityLifecycleStateModel]:
    return (
        db.query(EntityLifecycleStateModel)
        .order_by(desc(EntityLifecycleStateModel.updated_at))
        .limit(limit)
        .all()
    )


def get_lifecycle_state_map(db: Session) -> dict[str, EntityLifecycleStateModel]:
    """Return {entity_id: EntityLifecycleStateModel} for heatmap synchronization."""
    rows = db.query(EntityLifecycleStateModel).all()
    return {r.entity_id: r for r in rows}


def overlay_lifecycle_on_node_tile(lc: EntityLifecycleStateModel) -> dict[str, Any]:
    """Build synchronized heatmap tile overrides from deterministic EntityLifecycleStateModel."""
    if lc.stage == "RESOLVED":
        return {
            "severity": "OK",
            "severity_tier": "HEALTHY",
            "tile_hex": "#2EC48B",
            "color": "green",
            "node_failure_risk_score": 4.0,
            "estimated_revenue_at_risk_usd": 0.0,
            "gpu_hours_at_risk": 0.0,
            "hitl_lock_state": "NONE",
            "lifecycle_stage": "RESOLVED",
            "lifecycle_progress": "Restored",
            "lifecycle_just_restored": bool(lc.just_restored),
            "plain_status": lc.final_outcome_brief or "All benchmarks passed — node restored",
        }
    if lc.stage == "MANUAL_INTERVENTION_NEEDED":
        return {
            "severity": "CRITICAL",
            "severity_tier": "CRITICAL",
            "tile_hex": "#F9576E",
            "color": "red",
            "node_failure_risk_score": 98.0,
            "estimated_revenue_at_risk_usd": round(lc.revenue_at_risk_usd_per_min * 45.0, 2),
            "hitl_lock_state": "MANUAL_INTERVENTION_NEEDED",
            "pending_hitl_action_id": lc.hitl_action_id or None,
            "lifecycle_stage": "MANUAL_INTERVENTION_NEEDED",
            "lifecycle_progress": "RMA Req",
            "lifecycle_just_restored": False,
            "plain_status": f"Manual intervention needed ({lc.escalation_ticket_id})",
        }
    if lc.stage in ("REMEDIATING", "BENCHMARK_TESTING"):
        prog = (
            f"Bench {lc.benchmarks_passed_count}/{lc.benchmarks_total_count}"
            if lc.stage == "BENCHMARK_TESTING"
            else "Fixing..."
        )
        return {
            "severity": "WARNING",
            "severity_tier": "WARNING",
            "tile_hex": "#F8C136",
            "color": "amber",
            "node_failure_risk_score": 42.0 if lc.stage == "BENCHMARK_TESTING" else 58.0,
            "estimated_revenue_at_risk_usd": round(lc.revenue_at_risk_usd_per_min * 20.0, 2),
            "hitl_lock_state": f"LIFECYCLE_{lc.stage}",
            "lifecycle_stage": lc.stage,
            "lifecycle_progress": prog,
            "lifecycle_just_restored": False,
            "plain_status": f"{lc.stage}: {lc.remediation_action[:100]}",
        }
    return {
        "severity": "CRITICAL",
        "severity_tier": "CRITICAL",
        "tile_hex": "#F9576E",
        "color": "red",
        "node_failure_risk_score": 94.0,
        "estimated_revenue_at_risk_usd": round(lc.revenue_at_risk_usd_per_min * 45.0, 2),
        "hitl_lock_state": "LIFECYCLE_ALERT_RAISED",
        "lifecycle_stage": "ALERT_RAISED",
        "lifecycle_progress": "Alert!",
        "lifecycle_just_restored": False,
        "plain_status": f"Alert Raised: {lc.alert_type} ({lc.active_gpu_count} GPUs • {lc.gpu_hours_saved:.1f} GPU-hrs at risk)",
    }
