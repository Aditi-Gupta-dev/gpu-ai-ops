"""Generate additive synthetic datasets for closed-loop triage, 2-role RBAC, audit logs, and self-learning ML feedback.

Writes three additive CSVs in the repository root without altering any existing validated CSV:
- coreweave_closed_loop_triage_seed.csv
- coreweave_triage_audit_history.csv
- coreweave_ml_feedback_samples.csv
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RNG = random.Random(42)
NP_RNG = np.random.default_rng(42)


def _strategy_and_role(category: str, resolution_mode: str, severity: str, escalated: bool) -> tuple[str, str]:
    cat = (category or "").upper()
    if resolution_mode == "AI_AUTO_RESOLVED":
        if cat in ("STORAGE_NETWORK",):
            return "STORAGE_LINK_REROUTE_AUTO_VERIFY", "ai_autonomous"
        if cat in ("PCIE_FABRIC", "NVLINK_INTERCONNECT", "INFINIBAND_NETWORK"):
            return "FABRIC_LINK_SELF_HEAL_VERIFY", "ai_autonomous"
        if cat in ("FIRMWARE_LIFECYCLE", "QUALIFICATION_GATE", "SENSOR_TELEMETRY"):
            return "SENSOR_FIRMWARE_SELF_HEAL", "ai_autonomous"
        return "TRANSIENT_CLEARED_BOUNCE", "ai_autonomous"

    if escalated:
        return "ESCALATION_COMMAND_WAR_ROOM", "admin"
    if cat in ("THERMAL_COOLING",):
        return "CDU_THERMAL_REBALANCE", "facilities_ops"
    if cat in ("POWER_INFRA",):
        return "POWER_CAP_AND_CHILLER_TRIM", "facilities_ops"
    if cat in ("PCIE_FABRIC", "NVLINK_INTERCONNECT", "INFINIBAND_NETWORK"):
        return "FABRIC_OPTIC_AND_PCIE_REPAIR", "compute_sre"
    if cat in ("STORAGE_NETWORK",):
        return "NVME_RDMA_FAILOVER_REPAIR", "compute_sre"
    return "GPU_DRAIN_RESET_OR_RMA", "compute_sre"


def generate_all(dataset_dir: Path = ROOT) -> dict[str, int]:
    topo = pd.read_csv(dataset_dir / "coreweave_topology_firmware_baselines.csv")
    incidents = pd.read_csv(dataset_dir / "coreweave_incident_history.csv", keep_default_na=False)
    tickets = pd.read_csv(dataset_dir / "coreweave_repair_ticket_history.csv", keep_default_na=False)
    alerts = pd.read_csv(dataset_dir / "coreweave_alert_events.csv", keep_default_na=False)
    nf_df = pd.read_csv(dataset_dir / "coreweave_node_failure_agent_5000.csv", keep_default_na=False)

    inc_by_id = {r["incident_id"]: r for r in incidents.to_dict(orient="records")}
    transient_alerts = alerts[alerts["event_status"] == "TRANSIENT_CLEARED"].to_dict(orient="records")
    all_nodes = topo["node_id"].astype(str).tolist()
    node_meta = {r["node_id"]: r for r in topo.to_dict(orient="records")}

    # 1. coreweave_closed_loop_triage_seed.csv (~140 rows: ~65 AI_AUTO_RESOLVED + ~75 MANUAL_RBAC)
    closed_loop_rows: list[dict[str, object]] = []
    idx = 1

    # AI auto-resolved non-hardware/non-thermal historical P3/P4 incidents + transient clears
    auto_candidates = [
        r
        for r in incidents.to_dict(orient="records")
        if r["root_cause_category"] in (
            "STORAGE_NETWORK",
            "PCIE_FABRIC",
            "NVLINK_INTERCONNECT",
            "INFINIBAND_NETWORK",
            "FIRMWARE_LIFECYCLE",
            "QUALIFICATION_GATE",
            "SENSOR_TELEMETRY",
        )
        and r["incident_severity"] in ("P3", "P4")
    ]
    for inc in auto_candidates[:45]:
        strat, _ = _strategy_and_role(inc["root_cause_category"], "AI_AUTO_RESOLVED", inc["incident_severity"], False)
        closed_loop_rows.append(
            {
                "record_id": f"CLT-{idx:04d}",
                "incident_id": inc["incident_id"],
                "ticket_id": f"TKT-AUTO-{idx:04d}",
                "node_id": inc["node_id"],
                "rack_id": inc["rack_id"],
                "cluster_id": inc["cluster_id"],
                "root_cause_category": inc["root_cause_category"],
                "severity": inc["incident_severity"],
                "resolution_mode": "AI_AUTO_RESOLVED",
                "resolution_strategy": strat,
                "assigned_rbac_role": "ai_autonomous",
                "ticket_action": "AUTO_VERIFIED",
                "actor_email": "agent4-autonomous@coreweave-ai.ops",
                "actor_role": "ai_autonomous",
                "ai_verification_summary": (
                    f"AI Triage verified non-recurring {inc['root_cause_category']} ({inc['incident_severity']}) "
                    f"on {inc['node_id']} cleared cleanly after read-only diagnostic check ({strat})."
                ),
                "confidence_score": round(RNG.uniform(0.86, 0.98), 3),
                "duration_seconds": RNG.randint(18, 95),
                "created_at": inc["first_detected_at"],
            }
        )
        idx += 1

    # Add 25 transient bounce AI auto-resolved cases from transient alerts
    for al in transient_alerts[:25]:
        closed_loop_rows.append(
            {
                "record_id": f"CLT-{idx:04d}",
                "incident_id": f"INC-TRANS-{idx:04d}",
                "ticket_id": f"TKT-AUTO-{idx:04d}",
                "node_id": al["node_id"],
                "rack_id": al["rack_id"],
                "cluster_id": al["cluster_id"],
                "root_cause_category": al["alert_category"],
                "severity": "P4",
                "resolution_mode": "AI_AUTO_RESOLVED",
                "resolution_strategy": "TRANSIENT_CLEARED_BOUNCE",
                "assigned_rbac_role": "ai_autonomous",
                "ticket_action": "AUTO_VERIFIED",
                "actor_email": "agent4-autonomous@coreweave-ai.ops",
                "actor_role": "ai_autonomous",
                "ai_verification_summary": (
                    f"Transient telemetry spike {al['alert_type']} ({al['metric_name']}={al['observed_value']}) "
                    f"on {al['node_id']} returned within nominal threshold without customer impact."
                ),
                "confidence_score": round(RNG.uniform(0.90, 0.99), 3),
                "duration_seconds": RNG.randint(12, 45),
                "created_at": al["timestamp"],
            }
        )
        idx += 1

    # Manual RBAC ticket resolution rows (compute_sre, facilities_ops, admin)
    for t in tickets.to_dict(orient="records")[:70]:
        inc = inc_by_id.get(t["incident_id"], {})
        cat = str(inc.get("root_cause_category", "GPU_HARDWARE"))
        sev = str(t["severity"])
        esc = str(t.get("escalation_flag", "")).upper() in ("TRUE", "YES", "1")
        strat, rbac_role = _strategy_and_role(cat, "MANUAL_RBAC", sev, False)
        if rbac_role == "facilities_ops":
            actor_email = "facilities-ops@coreweave-ai.ops"
        else:
            actor_email = "compute-sre@coreweave-ai.ops"
        action = "COMPLETED" if t["ticket_status"] in ("RESOLVED", "CLOSED", "COMPLETED") else "ACKNOWLEDGED"
        if esc and t["ticket_status"] not in ("RESOLVED", "CLOSED", "COMPLETED"):
            action = "ESCALATED"
            rbac_role = "admin"
            actor_email = "admin@coreweave-ai.ops"
        closed_loop_rows.append(
            {
                "record_id": f"CLT-{idx:04d}",
                "incident_id": t["incident_id"],
                "ticket_id": t["ticket_id"],
                "node_id": inc.get("node_id", "cw-node-001"),
                "rack_id": inc.get("rack_id", "rack-01"),
                "cluster_id": inc.get("cluster_id", "cw-cls-01"),
                "root_cause_category": cat,
                "severity": sev,
                "resolution_mode": "MANUAL_RBAC",
                "resolution_strategy": strat,
                "assigned_rbac_role": rbac_role,
                "ticket_action": action,
                "actor_email": actor_email,
                "actor_role": rbac_role,
                "ai_verification_summary": f"RBAC queue {rbac_role} executed {action} via strategy {strat}.",
                "confidence_score": 0.93,
                "duration_seconds": RNG.randint(240, 1600),
                "created_at": t["ticket_created_at"],
            }
        )
        idx += 1

    closed_loop_df = pd.DataFrame(closed_loop_rows)
    closed_loop_df.to_csv(dataset_dir / "coreweave_closed_loop_triage_seed.csv", index=False)

    # 2. coreweave_triage_audit_history.csv (~520 immutable events across all 50 nodes)
    audit_rows: list[dict[str, object]] = []
    aud_idx = 1

    # Ensure every node has baseline health / diagnostic / failure / resolution audit coverage
    for node_id in all_nodes:
        meta = node_meta[node_id]
        audit_rows.append(
            {
                "audit_id": f"AUD-{aud_idx:05d}",
                "cluster_id": meta["cluster_id"],
                "rack_id": meta["rack_id"],
                "node_id": node_id,
                "alert_id": "",
                "incident_id": "",
                "ticket_id": "",
                "event_type": "NODE_DIAGNOSTIC_SCAN",
                "actor_type": "AI_AGENT",
                "actor_id": "agent1-watchdog@coreweave-ai.ops",
                "actor_role": "ai_autonomous",
                "previous_state": "MONITORING",
                "new_state": "VERIFIED_BASELINE",
                "resolution_mode": "AI_AUTO_RESOLVED",
                "resolution_strategy": "TRANSIENT_CLEARED_BOUNCE",
                "assigned_rbac_role": "ai_autonomous",
                "summary": f"Baseline passive telemetry & ECC health scan passed for {node_id} ({meta['gpu_model']}).",
                "details_json": json.dumps({"gpu_model": meta["gpu_model"], "rack_id": meta["rack_id"]}),
                "timestamp_utc": "2026-10-25T12:00:00Z",
            }
        )
        aud_idx += 1

    # Add closed-loop audit records (~280 from closed_loop_rows + alerts/incidents)
    for row in closed_loop_rows:
        is_auto = row["resolution_mode"] == "AI_AUTO_RESOLVED"
        audit_rows.append(
            {
                "audit_id": f"AUD-{aud_idx:05d}",
                "cluster_id": row["cluster_id"],
                "rack_id": row["rack_id"],
                "node_id": row["node_id"],
                "alert_id": "",
                "incident_id": row["incident_id"],
                "ticket_id": row["ticket_id"],
                "event_type": "AI_AUTO_RESOLVED" if is_auto else f"TICKET_{row['ticket_action']}",
                "actor_type": "AI_AGENT" if is_auto else str(row["actor_role"]).upper(),
                "actor_id": row["actor_email"],
                "actor_role": row["actor_role"],
                "previous_state": "DETECTED" if is_auto else "OPEN",
                "new_state": "AUTO_RESOLVED" if is_auto else str(row["ticket_action"]),
                "resolution_mode": row["resolution_mode"],
                "resolution_strategy": row["resolution_strategy"],
                "assigned_rbac_role": row["assigned_rbac_role"],
                "summary": row["ai_verification_summary"],
                "details_json": json.dumps(
                    {
                        "severity": row["severity"],
                        "category": row["root_cause_category"],
                        "confidence": row["confidence_score"],
                        "duration_s": row["duration_seconds"],
                    }
                ),
                "timestamp_utc": row["created_at"],
            }
        )
        aud_idx += 1

    # Add alert failure + correlation audit entries across nodes (~330 entries -> total ~520)
    for a in alerts[alerts["event_status"] == "CORRELATED"].to_dict(orient="records")[:330]:
        audit_rows.append(
            {
                "audit_id": f"AUD-{aud_idx:05d}",
                "cluster_id": a["cluster_id"],
                "rack_id": a["rack_id"],
                "node_id": a["node_id"],
                "alert_id": a["alert_id"],
                "incident_id": a["incident_id"],
                "ticket_id": "",
                "event_type": "FAILURE_ALERT_CORRELATED",
                "actor_type": "AI_AGENT",
                "actor_id": a["source_agent"],
                "actor_role": "ai_autonomous",
                "previous_state": "RAW_TELEMETRY",
                "new_state": "CORRELATED",
                "resolution_mode": "PENDING_TRIAGE",
                "resolution_strategy": "",
                "assigned_rbac_role": "facilities_ops"
                if a["alert_category"] in ("THERMAL_COOLING", "POWER_INFRA")
                else "compute_sre",
                "summary": f"{a['severity']} {a['alert_type']} on {a['node_id']} correlated into {a['incident_id']}.",
                "details_json": json.dumps(
                    {
                        "metric": a["metric_name"],
                        "observed": a["observed_value"],
                        "threshold": a["threshold_value"],
                    }
                ),
                "timestamp_utc": a["timestamp"],
            }
        )
        aud_idx += 1

    audit_df = pd.DataFrame(audit_rows)
    audit_df.to_csv(dataset_dir / "coreweave_triage_audit_history.csv", index=False)

    # 3. coreweave_ml_feedback_samples.csv (~300 leak-free pre-fix feature snapshots + verified outcome labels)
    # Sample balanced realistic snapshots across fault, precursor, benign XID, and healthy transient rows
    fault_pool = nf_df[nf_df["node_agent_verdict"] == "FAIL"].copy()
    precursor_pool = nf_df[
        (nf_df["node_agent_verdict"] != "FAIL") & (nf_df["failure_within_72h"] == 1)
    ].copy()
    benign_pool = nf_df[nf_df["xid_error_code"].isin([63, 94])].copy()
    healthy_pool = nf_df[
        (nf_df["node_agent_verdict"] != "FAIL")
        & (nf_df["failure_within_72h"] == 0)
        & (~nf_df["xid_error_code"].isin([63, 94]))
    ].copy()

    selected_parts = [
        fault_pool.sample(n=min(120, len(fault_pool)), random_state=42),
        precursor_pool.sample(n=min(80, len(precursor_pool)), random_state=42),
        benign_pool.sample(n=min(30, len(benign_pool)), random_state=42),
        healthy_pool.sample(n=min(70, len(healthy_pool)), random_state=42),
    ]
    sample_base = pd.concat(selected_parts, ignore_index=True)

    # Sort chronologically so prior_verified_fault_fixes & prior_false_positive_clears remain strictly causal
    sample_base = sample_base.sort_values(["timestamp_utc", "node_id", "gpu_id"]).reset_index(drop=True)

    node_fault_counts: dict[str, int] = {}
    node_fp_counts: dict[str, int] = {}
    feedback_rows: list[dict[str, object]] = []

    base_dt = datetime(2026, 10, 26, 0, 0, tzinfo=timezone.utc)
    for i, r in enumerate(sample_base.to_dict(orient="records"), start=1):
        nid = str(r["node_id"])
        is_fail = str(r["node_agent_verdict"]) == "FAIL"
        is_f72 = int(r["failure_within_72h"]) == 1
        is_benign_xid = int(r["xid_error_code"]) in (63, 94)

        if is_fail:
            verdict = "CONFIRMED_FAULT"
            source_type = "HITL_CORDON_EXECUTED" if i % 2 == 0 else "MANUAL_TICKET_COMPLETED"
            strategy = "GPU_DRAIN_RESET_OR_RMA"
            weight = 2.0
            y_rt, y_72 = 1, 1
        elif is_f72:
            verdict = "CONFIRMED_FAULT"
            source_type = "MANUAL_TICKET_COMPLETED"
            strategy = "PREEMPTIVE_CHECKPOINT_DRAIN"
            weight = 1.8
            y_rt, y_72 = 0, 1
        elif is_benign_xid:
            verdict = "BENIGN_REBOOT"
            source_type = "AI_AUTO_RESOLVED"
            strategy = "SENSOR_FIRMWARE_SELF_HEAL"
            weight = 1.6
            y_rt, y_72 = 0, 0
        else:
            verdict = "FALSE_POSITIVE_TRANSIENT"
            source_type = "AI_AUTO_RESOLVED" if i % 3 != 0 else "QUARANTINE_RELEASED"
            strategy = "TRANSIENT_CLEARED_BOUNCE"
            weight = 1.5
            y_rt, y_72 = 0, 0

        # Snapshot strictly captures prior history counts BEFORE recording current outcome
        prior_faults = node_fault_counts.get(nid, 0)
        prior_fp = node_fp_counts.get(nid, 0)

        captured_ts = (base_dt + timedelta(minutes=15 * i)).strftime("%Y-%m-%d %H:%M:%S")
        feedback_rows.append(
            {
                "feedback_id": f"MLF-{i:05d}",
                "captured_at": captured_ts,
                "timestamp_utc": r["timestamp_utc"],
                "region": r["region"],
                "cluster_id": r["cluster_id"],
                "node_id": nid,
                "gpu_id": r["gpu_id"],
                "gpu_model": r["gpu_model"],
                "gpu_count": int(r["gpu_count"]),
                "part_age_days": int(r["part_age_days"]),
                "manufacturing_batch_id": r["manufacturing_batch_id"],
                "prior_repair_count": int(r["prior_repair_count"]),
                "active_job_id": r["active_job_id"],
                "node_uptime_hours": float(r["node_uptime_hours"]),
                "gpu_temp_c": float(r["gpu_temp_c"]),
                "gpu_power_w": float(r["gpu_power_w"]),
                "xid_error_code": int(r["xid_error_code"]),
                "sram_dbe_count": int(r["sram_dbe_count"]),
                "hbm_remapped_rows": int(r["hbm_remapped_rows"]),
                "row_remap_pending_flag": r["row_remap_pending_flag"],
                "pcie_replay_per_min": float(r["pcie_replay_per_min"]),
                "pcie_link_gen_width": r["pcie_link_gen_width"],
                "nvlink_crc_flit_errors": int(r["nvlink_crc_flit_errors"]),
                "nvlink_active_links": int(r["nvlink_active_links"]),
                "ib_port_rate_gbps": int(r["ib_port_rate_gbps"]),
                "ib_symbol_errors_15m": int(r["ib_symbol_errors_15m"]),
                "gpu_utilization_pct": float(r["gpu_utilization_pct"]),
                "source_event_type": source_type,
                "source_ref_id": f"REF-{i:05d}",
                "resolution_strategy": strategy,
                "operator_verdict": verdict,
                "verified_y_realtime": y_rt,
                "verified_y_72h": y_72,
                "prior_verified_fault_fixes": prior_faults,
                "prior_false_positive_clears": prior_fp,
                "sample_weight": weight,
                "notes": f"Verified via {source_type} ({strategy})",
            }
        )

        # Update causal counters AFTER capturing current sample
        if y_rt == 1 or y_72 == 1:
            node_fault_counts[nid] = prior_faults + 1
        else:
            node_fp_counts[nid] = prior_fp + 1

    feedback_df = pd.DataFrame(feedback_rows)
    feedback_df.to_csv(dataset_dir / "coreweave_ml_feedback_samples.csv", index=False)

    return {
        "closed_loop_rows": len(closed_loop_df),
        "audit_rows": len(audit_df),
        "ml_feedback_rows": len(feedback_df),
    }


if __name__ == "__main__":
    counts = generate_all()
    print(json.dumps(counts, indent=2))
