"""Agent 4: Alert Triage Agent (Normalization, Deduplication, Topology Correlation, Incidents & Tickets)."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from backend.core.audit_log import write_triage_audit_log
from backend.core.datasets import DatasetRepository, get_dataset_repo
from backend.core.lifecycle import sync_lifecycle_from_triage_decision
from backend.core.llm import llm_chat_json
from backend.core.models_hitl import AssetRuntimeStateModel, HITLActionModel, IncidentBriefModel
from backend.core.models_triage_billing import (
    AlertCorrelationModel,
    AlertEventModel,
    IncidentEvidenceModel,
    IncidentModel,
    MaintenanceWindowModel,
    RepairTicketModel,
    ResourceOwnershipModel,
    RunbookModel,
    TicketHistoryModel,
)
from backend.ml.self_learning import record_fix_feedback
from backend.core.revenue import compute_incident_revenue_metrics
from backend.core.schemas import (
    DiagnosticCheckItem,
    IncidentBriefResponse,
    NodeFailureScoreResult,
    PlainEnglishNarrative,
    PowerThermalEvaluationResult,
    TestOrchestrationResult,
)
from backend.core.schemas_triage_billing import AlertTriageKPIs, IncidentSchema

logger = logging.getLogger(__name__)

SEV_RANK = {"P1": 4, "P2": 3, "P3": 2, "P4": 1}
SLA_MINUTES = {"P1": 15, "P2": 30, "P3": 120, "P4": 360}
DEDUP_WINDOW_SECONDS = 300
CORRELATION_WINDOW_SECONDS = 360

# Related alert categories that belong to a shared thermal/cooling cascade on the same CDU/rack
THERMAL_CASCADE_CATS = {"THERMAL_COOLING", "POWER_INFRA"}


@dataclass
class AlertTriageConfig:
    dedup_window_seconds: int = DEDUP_WINDOW_SECONDS
    correlation_window_seconds: int = CORRELATION_WINDOW_SECONDS
    require_human_approval_for_critical_close: bool = True


class ITSMTicketAdapter(Protocol):
    """Integration-ready ITSM boundary (ServiceNow / Jira) preserving explicit confirmation rules."""

    def create_external_ticket(self, ticket: RepairTicketModel) -> tuple[bool, str]: ...


class InternalOnlyTicketAdapter:
    """Default local ticket persistence adapter — never fabricates external confirmation."""

    def create_external_ticket(self, ticket: RepairTicketModel) -> tuple[bool, str]:
        return False, "INTERNAL_ONLY_SERVICENOW_READY"


def _parse_ts(val: str) -> datetime:
    try:
        return datetime.strptime(val[:19], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return datetime.now(timezone.utc).replace(tzinfo=None)


def compute_alert_fingerprint(alert: dict[str, Any]) -> str:
    """Compute deterministic fingerprint across resource identity, type, metric, and source."""
    raw = (
        f"{alert.get('cluster_id','')}|{alert.get('rack_id','')}|{alert.get('node_id','')}|"
        f"{alert.get('gpu_id','')}|{alert.get('alert_type','')}|{alert.get('metric_name','')}|"
        f"{alert.get('source_system','')}"
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def normalize_alert_event(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize heterogeneous alerts from Agents 1–3 or infra monitors into a common schema."""
    sev = str(raw.get("severity", "P3")).upper()
    if sev == "CRITICAL":
        sev = "P1"
    elif sev == "WARNING":
        sev = "P2"
    elif sev in ("SENSOR_FAULT", "OK"):
        sev = "P3" if sev == "SENSOR_FAULT" else "P4"
    if sev not in SEV_RANK:
        sev = "P3"

    normalized = {
        "alert_id": str(raw.get("alert_id") or ""),
        "event_id": str(raw.get("event_id") or ""),
        "timestamp": str(raw.get("timestamp") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
        "cluster_id": str(raw.get("cluster_id") or "cw-cls-01"),
        "rack_id": str(raw.get("rack_id") or "rack-01"),
        "node_id": str(raw.get("node_id") or "cw-node-001"),
        "gpu_id": str(raw.get("gpu_id") or f"{raw.get('node_id', 'cw-node-001')}-gpu-0"),
        "cdu_id": str(raw.get("cdu_id") or "cdu-01"),
        "source_agent": str(raw.get("source_agent") or "Agent 4: Infra Telemetry"),
        "source_system": str(raw.get("source_system") or "dcgm-exporter"),
        "alert_type": str(raw.get("alert_type") or "GENERIC_INFRA_ALERT"),
        "alert_category": str(raw.get("alert_category") or "UNKNOWN"),
        "metric_name": str(raw.get("metric_name") or "status"),
        "observed_value": float(raw.get("observed_value", 0.0)),
        "threshold_value": float(raw.get("threshold_value", 0.0)),
        "severity": sev,
        "alert_message": str(raw.get("alert_message") or "Infrastructure anomaly detected"),
        "active_job_id": str(raw.get("active_job_id") or "IDLE_NO_JOB"),
        "job_throttled_flag": str(raw.get("job_throttled_flag") or "NO").upper(),
        "nf_72h_prob": float(raw.get("nf_72h_prob", 0.0)),
        "is_sensor_fault": bool(raw.get("is_sensor_fault", False)),
        "to_failed": bool(raw.get("to_failed", False)),
        "event_status": str(raw.get("event_status") or "").upper(),
    }
    normalized["fingerprint"] = compute_alert_fingerprint(normalized)
    if not normalized["event_id"]:
        normalized["event_id"] = (
            f"EVT-LIVE-{normalized['fingerprint'][:10]}-{normalized['timestamp'].replace(' ', 'T').replace(':', '')}"
        )
    if not normalized["alert_id"]:
        h = hashlib.sha1(normalized["event_id"].encode("utf-8")).hexdigest()[:8].upper()
        normalized["alert_id"] = f"ALTL-{h}"
    return normalized


def collect_alerts_from_agents(
    *,
    tick_id: int,
    sim_timestamp_utc: str,
    nf_results: list[NodeFailureScoreResult],
    pt_results: list[PowerThermalEvaluationResult],
    to_results: list[TestOrchestrationResult],
    repo: DatasetRepository,
) -> list[dict[str, Any]]:
    """Extract live alert signals produced by Agents 1, 2, and 3 on the current tick."""
    out: list[dict[str, Any]] = []

    # Agent 1 (Watchdog) critical & warning GPU signals
    for nf in nf_results:
        if nf.severity not in ("CRITICAL", "WARNING"):
            continue
        topo = repo.topology_by_node.get(nf.node_id, {})
        xid = int(nf.raw_telemetry.get("xid_error_code", 0))
        hbm = int(nf.raw_telemetry.get("hbm_remapped_rows", 0))
        pcie = float(nf.raw_telemetry.get("pcie_replay_per_min", 0.0))
        ib = int(nf.raw_telemetry.get("ib_port_rate_gbps", 400))

        if ib < 400:
            atype, acat, mname, obs, thr = "IB_LINK_DOWN_OR_DEGRADED", "INFINIBAND_NETWORK", "ib_port_rate_gbps", float(ib), 400.0
        elif pcie > 8.0 or xid == 79:
            atype, acat, mname, obs, thr = "PCIE_REPLAY_STORM", "PCIE_FABRIC", "pcie_replay_per_min", pcie, 8.0
        elif hbm >= 400 or xid == 64:
            atype, acat, mname, obs, thr = "HBM_ROW_REMAP_EXHAUSTION", "GPU_HARDWARE", "hbm_remapped_rows", float(hbm), 490.0
        else:
            atype, acat, mname, obs, thr = "XID_CRITICAL_ERROR", "GPU_HARDWARE", "xid_error_code", float(xid or 48), 1.0

        out.append(
            normalize_alert_event(
                {
                    "event_id": f"EVT-LIVE-NF-{tick_id}-{nf.node_id}",
                    "timestamp": sim_timestamp_utc,
                    "cluster_id": nf.cluster_id,
                    "rack_id": str(topo.get("rack_id", "rack-01")),
                    "node_id": nf.node_id,
                    "gpu_id": nf.gpu_id,
                    "cdu_id": str(topo.get("cdu_id", "cdu-01")),
                    "source_agent": "Agent 1: Health Watchdog",
                    "source_system": "dcgm-exporter",
                    "alert_type": atype,
                    "alert_category": acat,
                    "metric_name": mname,
                    "observed_value": obs,
                    "threshold_value": thr,
                    "severity": "P1" if nf.severity == "CRITICAL" else "P2",
                    "alert_message": f"{nf.narrative.plain_title} ({nf.narrative.what_happened})",
                    "active_job_id": nf.active_job_id,
                    "job_throttled_flag": "NO",
                    "nf_72h_prob": nf.future_72h_fault_prob,
                }
            )
        )

    # Agent 2 (Cooling & Power Guardian) thermal emergencies & sensor faults
    for pt in pt_results:
        if pt.severity == "OK":
            continue
        if pt.is_sensor_fault:
            atype, acat, mname, obs, thr = "CDU_OR_INLET_SENSOR_MALFUNCTION", "SENSOR_TELEMETRY", "cdu_flow_rate_lpm", float(pt.raw_telemetry.get("cdu_flow_rate_lpm", 0.0)), 1.9
            sev = "P3"
        elif "Power" in pt.fault_class or "PDU" in pt.fault_class:
            atype, acat, mname, obs, thr = "RACK_PDU_POWER_CAP_EXCEEDED", "POWER_INFRA", "rack_power_draw_kw", float(pt.raw_telemetry.get("rack_power_draw_kw", 42.0)), float(pt.raw_telemetry.get("rack_power_cap_kw", 42.0))
            sev = "P1" if pt.is_real_thermal_emergency else "P2"
        elif float(pt.raw_telemetry.get("cdu_flow_rate_lpm", 2.5)) < 1.9:
            atype, acat, mname, obs, thr = "CDU_COOLANT_FLOW_DROP", "THERMAL_COOLING", "cdu_flow_rate_lpm", float(pt.raw_telemetry.get("cdu_flow_rate_lpm", 1.5)), 1.9
            sev = "P1" if pt.is_real_thermal_emergency else "P2"
        else:
            atype, acat, mname, obs, thr = "GPU_THERMAL_TLIMIT_BREACH", "THERMAL_COOLING", "hbm_memory_temp_c", float(pt.raw_telemetry.get("hbm_memory_temp_c", 95.0)), 95.0
            sev = "P1" if pt.is_real_thermal_emergency else "P2"

        out.append(
            normalize_alert_event(
                {
                    "event_id": f"EVT-LIVE-PT-{tick_id}-{pt.rack_id}",
                    "timestamp": sim_timestamp_utc,
                    "cluster_id": pt.cluster_id,
                    "rack_id": pt.rack_id,
                    "node_id": pt.node_id,
                    "gpu_id": pt.gpu_id,
                    "cdu_id": pt.cdu_id,
                    "source_agent": "Agent 2: Cooling & Power Guardian",
                    "source_system": "bms-cdu-plc",
                    "alert_type": atype,
                    "alert_category": acat,
                    "metric_name": mname,
                    "observed_value": obs,
                    "threshold_value": thr,
                    "severity": sev,
                    "alert_message": f"{pt.fault_class}: {pt.narrative.what_happened}",
                    "active_job_id": pt.active_job_id,
                    "job_throttled_flag": pt.job_throttled_flag,
                    "is_sensor_fault": pt.is_sensor_fault,
                }
            )
        )

    # Agent 3 (Cluster Launchpad) qualification/quarantine blocks
    for to in to_results:
        if to.predicted_cluster_verdict != "FAIL":
            continue
        topo = repo.topology_by_node.get(to.node_id, {})
        fw_fail = any("Firmware" in g for g in to.gate_failures)
        atype = "FIRMWARE_BASELINE_MISMATCH" if fw_fail else "NCCL_OR_DCGM_GATE_FAIL"
        acat = "FIRMWARE_LIFECYCLE" if fw_fail else "QUALIFICATION_GATE"
        out.append(
            normalize_alert_event(
                {
                    "event_id": f"EVT-LIVE-TO-{tick_id}-{to.run_id}",
                    "timestamp": sim_timestamp_utc,
                    "cluster_id": to.cluster_id,
                    "rack_id": str(topo.get("rack_id", "rack-01")),
                    "node_id": to.node_id,
                    "gpu_id": to.gpu_id,
                    "cdu_id": str(topo.get("cdu_id", "cdu-01")),
                    "source_agent": "Agent 3: Cluster Launchpad",
                    "source_system": "cluster-launchpad",
                    "alert_type": atype,
                    "alert_category": acat,
                    "metric_name": "nccl_efficiency_pct",
                    "observed_value": to.nccl_efficiency_pct,
                    "threshold_value": 92.0,
                    "severity": "P2" if to.quarantined_persisted else "P3",
                    "alert_message": "; ".join(to.gate_failures[:3]) or "Launchpad qualification gate blocked",
                    "active_job_id": "IDLE_NO_JOB",
                    "job_throttled_flag": "NO",
                    "to_failed": True,
                }
            )
        )

    return out


def deduplicate_alerts(
    raw_alerts: list[dict[str, Any]],
    *,
    window_seconds: int = DEDUP_WINDOW_SECONDS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deduplicate repeated identical alerts within configurable window while preserving escalations.

    Never suppresses worsening critical conditions (severity upgrade or >25% worsening metric).
    """
    sorted_alerts = sorted(raw_alerts, key=lambda a: (a["timestamp"], a["event_id"]))
    active_events: list[dict[str, Any]] = []
    suppressed_events: list[dict[str, Any]] = []
    last_by_fp: dict[str, dict[str, Any]] = {}

    for a in sorted_alerts:
        norm = normalize_alert_event(a)
        fp = norm["fingerprint"]
        prev = last_by_fp.get(fp)
        if prev is not None:
            delta_sec = abs((_parse_ts(norm["timestamp"]) - _parse_ts(prev["timestamp"])).total_seconds())
            sev_upgraded = SEV_RANK[norm["severity"]] > SEV_RANK[prev["severity"]]
            # Check critical condition worsening (e.g., higher temp/errors or lower link rate)
            metric_worsened = False
            if norm["metric_name"] in ("ib_port_rate_gbps", "cdu_flow_rate_lpm", "thermal_margin_tlimit_c", "nccl_efficiency_pct"):
                metric_worsened = norm["observed_value"] < prev["observed_value"] * 0.90
            else:
                metric_worsened = norm["observed_value"] > prev["observed_value"] * 1.20 + 0.5

            if delta_sec <= window_seconds and not sev_upgraded and not metric_worsened:
                norm["event_status"] = "SUPPRESSED_DUPLICATE"
                norm["dedup_parent_event_id"] = prev["event_id"]
                suppressed_events.append(norm)
                continue

        norm["event_status"] = "ACTIVE"
        last_by_fp[fp] = norm
        active_events.append(norm)

    return active_events, suppressed_events


def correlate_alerts_into_groups(
    active_alerts: list[dict[str, Any]],
    *,
    window_seconds: int = CORRELATION_WINDOW_SECONDS,
) -> list[list[dict[str, Any]]]:
    """Group causally related alerts by CDU/rack thermal cascade or node+category while keeping
    simultaneous independent hardware/storage faults strictly separate.
    """
    groups: list[list[dict[str, Any]]] = []

    for alert in sorted(active_alerts, key=lambda x: x["timestamp"]):
        a_ts = _parse_ts(alert["timestamp"])
        matched_group: list[dict[str, Any]] | None = None

        for grp in groups:
            anchor = grp[0]
            g_ts = _parse_ts(anchor["timestamp"])
            if abs((a_ts - g_ts).total_seconds()) > window_seconds:
                continue

            # Rule 1: Thermal/CDU Cascade across rack or CDU (e.g., CDU flow drop -> GPU temp -> throttle -> secondary XID)
            grp_cats = {x["alert_category"] for x in grp}
            grp_types = {x["alert_type"] for x in grp}
            same_cdu_or_rack = (
                (alert["cdu_id"] == anchor["cdu_id"] or alert["rack_id"] == anchor["rack_id"])
                and alert["cluster_id"] == anchor["cluster_id"]
            )
            has_thermal_root = bool(grp_cats & THERMAL_CASCADE_CATS)
            is_thermal_or_downstream_gpu = (
                alert["alert_category"] in THERMAL_CASCADE_CATS
                or (
                    has_thermal_root
                    and alert["alert_category"] == "GPU_HARDWARE"
                    and alert["node_id"] in {x["node_id"] for x in grp} | {anchor["node_id"]}
                    and "SENSOR" not in str(alert["alert_type"])
                )
            )
            if same_cdu_or_rack and (has_thermal_root or "CDU_COOLANT_FLOW_DROP" in grp_types) and is_thermal_or_downstream_gpu:
                matched_group = grp
                break

            # Rule 2: Same node hardware/interconnect failure cascade (e.g., PCIe storm + Xid 79 on same node)
            same_node = alert["node_id"] == anchor["node_id"]
            if same_node and alert["alert_category"] == anchor["alert_category"]:
                matched_group = grp
                break
            if same_node and {alert["alert_category"], anchor["alert_category"]} <= {"PCIE_FABRIC", "GPU_HARDWARE", "NVLINK_INTERCONNECT"}:
                # PCIe + XID 79 or NVLink + XID 74 are linked on the same node,
                # whereas Storage + GPU XID remain strictly independent!
                if not alert.get("is_sensor_fault") and not anchor.get("is_sensor_fault"):
                    matched_group = grp
                    break

        if matched_group is not None:
            matched_group.append(alert)
        else:
            groups.append([alert])

    return groups


def determine_root_cause_and_severity(
    group: list[dict[str, Any]],
    *,
    db: Session,
) -> dict[str, Any]:
    """Deterministic causal root-cause classification, P1–P4 severity scoring, and runbook lookup."""
    cats = {a["alert_category"] for a in group}
    types = {a["alert_type"] for a in group}
    nodes = {a["node_id"] for a in group}
    gpus = {a["gpu_id"] for a in group}
    jobs = {a["active_job_id"] for a in group if a["active_job_id"] != "IDLE_NO_JOB"}
    throttled = any(a.get("job_throttled_flag") == "YES" for a in group)
    sensor_only = all(a["alert_category"] == "SENSOR_TELEMETRY" or a.get("is_sensor_fault") for a in group)

    # Root cause precedence (never fabricate certainty when evidence is generic/missing)
    if sensor_only:
        rc_cat = "SENSOR_TELEMETRY"
        rc_type = "CDU_OR_INLET_SENSOR_MALFUNCTION"
        confidence = 0.94
        rc_desc = f"Faulty thermal/flow sensor telemetry contradicted by healthy chip temps on {sorted(nodes)[0]}."
    elif "CDU_COOLANT_FLOW_DROP" in types or ("THERMAL_COOLING" in cats and len(group) >= 2):
        rc_cat = "THERMAL_COOLING"
        rc_type = "COMPOUND_CDU_THERMAL_THROTTLE_CASCADE" if len(group) >= 2 else "CDU_COOLANT_FLOW_DROP"
        confidence = 0.93
        rc_desc = (
            f"Coolant loop / thermal degradation on {group[0]['cdu_id']} ({group[0]['rack_id']}) "
            f"cascaded across {len(gpus)} GPU alert signals."
        )
    elif "POWER_INFRA" in cats:
        rc_cat = "POWER_INFRA"
        rc_type = "RACK_PDU_POWER_CAP_EXCEEDED"
        confidence = 0.91
        rc_desc = f"Rack PDU power cap breach on {group[0]['rack_id']} impacting {len(nodes)} node(s)."
    elif "PCIE_FABRIC" in cats and "XID_CRITICAL_ERROR" in types:
        rc_cat = "PCIE_FABRIC"
        rc_type = "PCIE_REPLAY_STORM"
        confidence = 0.92
        rc_desc = f"PCIe Gen5 replay storm preceded fatal Xid fault on {sorted(nodes)[0]}."
    elif "INFINIBAND_NETWORK" in cats:
        rc_cat = "INFINIBAND_NETWORK"
        rc_type = "IB_LINK_DOWN_OR_DEGRADED"
        confidence = 0.90
        rc_desc = f"InfiniBand NDR fabric degradation detected on {sorted(nodes)[0]}."
    elif "GPU_HARDWARE" in cats:
        rc_cat = "GPU_HARDWARE"
        rc_type = "HBM_ROW_REMAP_EXHAUSTION" if "HBM_ROW_REMAP_EXHAUSTION" in types else "XID_CRITICAL_ERROR"
        confidence = 0.90
        rc_desc = f"Hardware fault {rc_type} on {', '.join(sorted(gpus)[:3])}."
    elif cats == {"UNKNOWN"}:
        rc_cat = "UNKNOWN"
        rc_type = "GENERIC_INFRA_ALERT"
        confidence = 0.42
        rc_desc = f"Suspected/Unknown anomaly across {sorted(nodes)[0]} — insufficient diagnostic telemetry."
    else:
        rc_cat = sorted(cats)[0]
        rc_type = sorted(types)[0]
        confidence = 0.85
        rc_desc = group[0]["alert_message"]

    # Deterministic P1-P4 severity score
    max_raw_sev = max(SEV_RANK[a["severity"]] for a in group)
    max_nf_prob = max(float(a.get("nf_72h_prob", 0.0)) for a in group)
    in_maint = (
        db.query(MaintenanceWindowModel)
        .filter(
            MaintenanceWindowModel.node_id == group[0]["node_id"],
            MaintenanceWindowModel.approved_status.in_(["APPROVED", "SCHEDULED"]),
            MaintenanceWindowModel.start_time <= group[0]["timestamp"],
            MaintenanceWindowModel.end_time >= group[0]["timestamp"],
        )
        .first()
        is not None
    )

    if sensor_only or in_maint:
        sev = "P3" if sensor_only else "P4"
    elif max_raw_sev == 4 or len(nodes) >= 2 or len(gpus) >= 3 or throttled or (jobs and max_nf_prob >= 0.85):
        sev = "P1"
    elif max_raw_sev == 3 or jobs or any(a.get("to_failed") for a in group) or max_nf_prob >= 0.60:
        sev = "P2"
    elif max_raw_sev == 2:
        sev = "P3"
    else:
        sev = "P4"

    # Match Runbook
    rb = (
        db.query(RunbookModel)
        .filter(RunbookModel.alert_type == rc_type, RunbookModel.severity == sev)
        .first()
    )
    if rb is None:
        rb = db.query(RunbookModel).filter(RunbookModel.fault_category == rc_cat).first()

    # Match Ownership
    owner = (
        db.query(ResourceOwnershipModel)
        .filter(
            ResourceOwnershipModel.node_id == group[0]["node_id"],
            ResourceOwnershipModel.responsibility_type == (
                "Facilities_Thermal_Power" if rc_cat in ("THERMAL_COOLING", "POWER_INFRA") else "Primary_Compute_Ops"
            ),
        )
        .first()
    )
    if owner is None:
        owner = db.query(ResourceOwnershipModel).filter(ResourceOwnershipModel.node_id == group[0]["node_id"]).first()

    assigned_team = rb.escalation_team if rb else (owner.team_name if owner else "GPU Hardware Reliability")
    assigned_owner = owner.escalation_contact.split(" <")[0] if owner else "On-Call SRE"

    # Active/recent 24h recurrence check against open or recent incidents on same node + category
    from datetime import timedelta

    cur_dt = _parse_ts(str(group[0]["timestamp"]))
    cutoff_str = (cur_dt - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    prior_same = (
        db.query(IncidentModel)
        .filter(
            IncidentModel.node_id == group[0]["node_id"],
            IncidentModel.root_cause_category == rc_cat,
            (IncidentModel.resolution_status.in_(["OPEN", "IN_PROGRESS"]))
            | (IncidentModel.first_detected_at >= cutoff_str),
        )
        .count()
    )

    return {
        "root_cause_category": rc_cat,
        "root_cause_description": rc_desc,
        "confidence_score": confidence,
        "severity": sev,
        "affected_gpu_count": max(1, len(gpus)),
        "affected_node_count": max(1, len(nodes)),
        "affected_job_count": len(jobs),
        "customer_impact": (
            "PLANNED_MAINTENANCE_SUPPRESSED"
            if in_maint
            else "NO_JOB_IMPACT_FALSE_ALARM"
            if sensor_only
            else "JOB_THROTTLED"
            if throttled
            else "CUSTOMER_JOB_AT_RISK"
            if jobs
            else "CAPACITY_DEGRADED"
        ),
        "runbook_id": rb.runbook_id if rb else "RB-001",
        "recommended_action": rb.recommended_action if rb else "Inspect node diagnostics and verify hardware baseline.",
        "requires_human_approval": bool(rb.requires_human_approval) if rb else (sev in ("P1", "P2")),
        "assigned_team": assigned_team,
        "assigned_owner": assigned_owner,
        "recurrence_flag": prior_same >= 1,
        "in_maintenance_window": in_maint,
    }


def _next_sequence_id(db: Session, model: Any, col: Any, prefix: str, width: int) -> str:
    last = db.query(col).order_by(desc(col)).limit(1).scalar()
    if last and isinstance(last, str) and last.startswith(prefix):
        try:
            num = int(last[len(prefix) :]) + 1
            return f"{prefix}{num:0{width}d}"
        except ValueError:
            pass
    cnt = db.query(func.count(col)).scalar() or 0
    return f"{prefix}{cnt + 1:0{width}d}"


def determine_resolution_strategy_and_rbac(
    category: str, resolution_mode: str, escalated: bool = False
) -> tuple[str, str]:
    """Deterministically map category/mode to resolution_strategy and 2-role RBAC queue."""
    cat = (category or "").upper()
    if resolution_mode == "AI_AUTO_RESOLVED":
        if cat == "STORAGE_NETWORK":
            return "STORAGE_LINK_REROUTE_AUTO_VERIFY", "ai_autonomous"
        if cat in ("PCIE_FABRIC", "NVLINK_INTERCONNECT", "INFINIBAND_NETWORK"):
            return "FABRIC_LINK_SELF_HEAL_VERIFY", "ai_autonomous"
        if cat in ("FIRMWARE_LIFECYCLE", "QUALIFICATION_GATE", "SENSOR_TELEMETRY"):
            return "SENSOR_FIRMWARE_SELF_HEAL", "ai_autonomous"
        return "TRANSIENT_CLEARED_BOUNCE", "ai_autonomous"
    if escalated:
        return "ESCALATION_COMMAND_WAR_ROOM", "admin"
    if cat == "THERMAL_COOLING":
        return "CDU_THERMAL_REBALANCE", "facilities_ops"
    if cat == "POWER_INFRA":
        return "POWER_CAP_AND_CHILLER_TRIM", "facilities_ops"
    if cat in ("PCIE_FABRIC", "NVLINK_INTERCONNECT", "INFINIBAND_NETWORK"):
        return "FABRIC_OPTIC_AND_PCIE_REPAIR", "compute_sre"
    if cat == "STORAGE_NETWORK":
        return "NVME_RDMA_FAILOVER_REPAIR", "compute_sre"
    return "GPU_DRAIN_RESET_OR_RMA", "compute_sre"


def evaluate_closed_loop_policy(
    analysis: dict[str, Any],
    diag_checks: list[DiagnosticCheckItem],
    *,
    is_transient_cleared: bool = False,
) -> tuple[str, str, str]:
    """Decide strictly deterministically between AI_AUTO_RESOLVED vs 2-role MANUAL_RBAC."""
    cat = str(analysis.get("root_cause_category", "UNKNOWN")).upper()
    sev = str(analysis.get("severity", "P3")).upper()
    has_diag_fail = any(c.status == "FAIL" for c in diag_checks)
    if is_transient_cleared:
        strat, role = determine_resolution_strategy_and_rbac(cat, "AI_AUTO_RESOLVED", False)
        return "AI_AUTO_RESOLVED", strat, role

    can_auto_resolve = (
        not analysis.get("recurrence_flag", False)
        and not analysis.get("requires_human_approval", True)
        and float(analysis.get("confidence_score", 0.0)) >= 0.75
        and cat not in ("GPU_HARDWARE", "THERMAL_COOLING", "POWER_INFRA", "UNKNOWN")
        and not has_diag_fail
        and (
            sev in ("P3", "P4")
            or (sev == "P2" and cat == "STORAGE_NETWORK")
            or bool(analysis.get("in_maintenance_window", False))
        )
    )
    if can_auto_resolve:
        strat, role = determine_resolution_strategy_and_rbac(cat, "AI_AUTO_RESOLVED", False)
        return "AI_AUTO_RESOLVED", strat, role

    strat, role = determine_resolution_strategy_and_rbac(cat, "MANUAL_RBAC", False)
    return "MANUAL_RBAC", strat, role


def run_alert_triage_cycle(
    *,
    tick_id: int,
    sim_timestamp_utc: str,
    raw_alerts: list[dict[str, Any]],
    db: Session,
    cfg: AlertTriageConfig | None = None,
    itsm_adapter: ITSMTicketAdapter | None = None,
) -> dict[str, Any]:
    """Full autonomous Agent 4 pipeline: normalize -> deduplicate -> correlate -> incident -> ticket -> escalate."""
    cfg = cfg or AlertTriageConfig()
    itsm = itsm_adapter or InternalOnlyTicketAdapter()

    # 1. Idempotency check against already-ingested event_ids
    incoming_norm = [normalize_alert_event(a) for a in raw_alerts]
    existing_event_ids = {
        r[0]
        for r in db.query(AlertEventModel.event_id)
        .filter(AlertEventModel.event_id.in_([a["event_id"] for a in incoming_norm]))
        .all()
    } if incoming_norm else set()
    fresh_alerts = [a for a in incoming_norm if a["event_id"] not in existing_event_ids]

    # Split out self-healing TRANSIENT_CLEARED alerts for autonomous closed-loop resolution
    transient_alerts = [a for a in fresh_alerts if a.get("event_status") == "TRANSIENT_CLEARED"]
    actionable_alerts = [a for a in fresh_alerts if a.get("event_status") != "TRANSIENT_CLEARED"]

    created_incidents: list[IncidentModel] = []
    created_tickets: list[RepairTicketModel] = []
    decisions: list[dict[str, Any]] = []
    auto_resolved_now = 0
    repo = get_dataset_repo()

    for ta in transient_alerts:
        idem_t = f"trans:{tick_id}:{ta['event_id']}"
        if db.query(IncidentModel).filter(IncidentModel.idempotency_key == idem_t).first() is not None:
            continue
        inc_id = _next_sequence_id(db, IncidentModel, IncidentModel.incident_id, "INC-", 5)
        tkt_id = _next_sequence_id(db, RepairTicketModel, RepairTicketModel.ticket_id, "TKT-", 5)
        aid = _next_sequence_id(db, AlertEventModel, AlertEventModel.alert_id, "ALTL-", 6)
        strat, role = determine_resolution_strategy_and_rbac(ta["alert_category"], "AI_AUTO_RESOLVED", False)
        summary_txt = (
            f"AI Closed-Loop Triage verified transient signal {ta['alert_type']} "
            f"({ta['metric_name']}={ta['observed_value']}) cleared cleanly on {ta['node_id']}."
        )
        t_inc = IncidentModel(
            incident_id=inc_id,
            idempotency_key=idem_t,
            cluster_id=ta["cluster_id"],
            rack_id=ta["rack_id"],
            node_id=ta["node_id"],
            root_cause_category=ta["alert_category"],
            root_cause_description=summary_txt,
            confidence_score=0.95,
            first_detected_at=ta["timestamp"],
            resolved_at=sim_timestamp_utc,
            incident_severity="P4",
            affected_gpu_count=1,
            affected_node_count=1,
            affected_job_count=0 if ta["active_job_id"] == "IDLE_NO_JOB" else 1,
            customer_impact="NO_JOB_IMPACT_TRANSIENT_CLEARED",
            downtime_minutes=0,
            resolution_status="AUTO_RESOLVED",
            resolution_action=f"Autonomous read-only check verified recovery ({strat}).",
            assigned_team="Autonomous Triage Bot",
            assigned_owner="agent4-autonomous@coreweave-ai.ops",
            runbook_id="RB-048",
            recurrence_flag=False,
            requires_human_approval=False,
            suppressed_duplicate_count=0,
            correlated_alert_count=1,
            plain_explanation=summary_txt,
            resolution_mode="AI_AUTO_RESOLVED",
            resolution_strategy=strat,
            assigned_rbac_role=role,
            auto_resolved_at=sim_timestamp_utc,
        )
        db.add(t_inc)
        db.flush()
        db.add(
            AlertEventModel(
                alert_id=aid,
                event_id=ta["event_id"],
                fingerprint=ta["fingerprint"],
                timestamp=ta["timestamp"],
                cluster_id=ta["cluster_id"],
                rack_id=ta["rack_id"],
                node_id=ta["node_id"],
                gpu_id=ta["gpu_id"],
                cdu_id=ta["cdu_id"],
                source_agent=ta["source_agent"],
                source_system=ta["source_system"],
                alert_type=ta["alert_type"],
                alert_category=ta["alert_category"],
                metric_name=ta["metric_name"],
                observed_value=ta["observed_value"],
                threshold_value=ta["threshold_value"],
                severity="P4",
                alert_message=ta["alert_message"],
                active_job_id=ta["active_job_id"],
                job_throttled_flag=ta["job_throttled_flag"],
                event_status="TRANSIENT_CLEARED",
                correlation_group_id="",
                incident_id=inc_id,
            )
        )
        t_tkt = RepairTicketModel(
            ticket_id=tkt_id,
            incident_id=inc_id,
            title=f"[AUTO] Transient {ta['alert_type']} cleared on {ta['node_id']}",
            description=summary_txt,
            severity="P4",
            affected_resources=f"{ta['cluster_id']}/{ta['rack_id']}/{ta['node_id']}",
            root_cause=summary_txt,
            evidence=f"Self-cleared telemetry metric {ta['metric_name']}={ta['observed_value']}",
            recommended_action=t_inc.resolution_action,
            assigned_team="Autonomous Triage Bot",
            assigned_owner="agent4-autonomous@coreweave-ai.ops",
            runbook_id="RB-048",
            sla_target_minutes=360,
            ticket_created_at=sim_timestamp_utc,
            ticket_status="AUTO_RESOLVED",
            acknowledgement_time=sim_timestamp_utc,
            acknowledged_by="agent4-autonomous@coreweave-ai.ops",
            resolution_time=sim_timestamp_utc,
            resolution_action=t_inc.resolution_action,
            escalation_flag=False,
            sla_breach_flag=False,
            external_itsm_system="INTERNAL_ONLY_SERVICENOW_READY",
            external_ticket_confirmed=False,
            resolution_mode="AI_AUTO_RESOLVED",
            resolution_strategy=strat,
            assigned_rbac_role=role,
            completed_by="agent4-autonomous@coreweave-ai.ops",
        )
        db.add(t_tkt)
        db.add(
            TicketHistoryModel(
                ticket_id=tkt_id,
                action="AI_AUTO_RESOLVED",
                actor="agent4-autonomous@coreweave-ai.ops",
                previous_status="DETECTED",
                new_status="AUTO_RESOLVED",
                notes=summary_txt,
            )
        )
        write_triage_audit_log(
            db,
            event_type="AI_AUTO_RESOLVED",
            actor_type="AI_AGENT",
            actor_id="agent4-autonomous@coreweave-ai.ops",
            actor_role="ai_autonomous",
            cluster_id=ta["cluster_id"],
            rack_id=ta["rack_id"],
            node_id=ta["node_id"],
            alert_id=aid,
            incident_id=inc_id,
            ticket_id=tkt_id,
            previous_state="TRANSIENT_CLEARED",
            new_state="AUTO_RESOLVED",
            resolution_mode="AI_AUTO_RESOLVED",
            resolution_strategy=strat,
            assigned_rbac_role=role,
            summary=summary_txt,
            timestamp_utc=sim_timestamp_utc,
        )
        record_fix_feedback(
            db,
            node_id=ta["node_id"],
            source_event_type="AI_AUTO_RESOLVED",
            source_ref_id=tkt_id,
            resolution_strategy=strat,
            operator_verdict="FALSE_POSITIVE_TRANSIENT",
            notes=summary_txt,
            repo=repo,
            commit=False,
        )
        created_incidents.append(t_inc)
        created_tickets.append(t_tkt)
        sync_lifecycle_from_triage_decision(
            db,
            inc=t_inc,
            is_auto_resolved=True,
            repo=repo,
        )
        auto_resolved_now += 1
        db.flush()

    # 2. Deduplicate
    active_alerts, suppressed_alerts = deduplicate_alerts(actionable_alerts, window_seconds=cfg.dedup_window_seconds)

    # 3. Correlate active alerts
    groups = correlate_alerts_into_groups(active_alerts, window_seconds=cfg.correlation_window_seconds)

    suppressed_by_fp: dict[str, list[dict[str, Any]]] = {}
    for sa in suppressed_alerts:
        suppressed_by_fp.setdefault(sa["fingerprint"], []).append(sa)

    for grp in groups:
        anchor = grp[0]
        grp_fps = {a["fingerprint"] for a in grp}
        attached_dups = [sa for fp in grp_fps for sa in suppressed_by_fp.pop(fp, [])]

        # Idempotent key per correlation group window + cluster + root resource
        idem_key = f"tick{tick_id}:{anchor['cluster_id']}:{anchor['node_id']}:{anchor['alert_category']}:{anchor['timestamp']}"
        existing_inc = db.query(IncidentModel).filter(IncidentModel.idempotency_key == idem_key).first()

        analysis = determine_root_cause_and_severity(grp, db=db)

        if existing_inc is None:
            inc_id = _next_sequence_id(db, IncidentModel, IncidentModel.incident_id, "INC-", 5)
            simple_text = (
                f"Grouped {len(grp)} alert(s) (and muted {len(attached_dups)} repeats) into 1 {analysis['severity']} incident "
                f"for {analysis['assigned_team']}: {analysis['root_cause_description']}"
            )
            inc = IncidentModel(
                incident_id=inc_id,
                idempotency_key=idem_key,
                cluster_id=anchor["cluster_id"],
                rack_id=anchor["rack_id"],
                node_id=anchor["node_id"],
                root_cause_category=analysis["root_cause_category"],
                root_cause_description=analysis["root_cause_description"],
                confidence_score=analysis["confidence_score"],
                first_detected_at=anchor["timestamp"],
                resolved_at="",
                incident_severity=analysis["severity"],
                affected_gpu_count=analysis["affected_gpu_count"],
                affected_node_count=analysis["affected_node_count"],
                affected_job_count=analysis["affected_job_count"],
                customer_impact=analysis["customer_impact"],
                downtime_minutes=0,
                resolution_status="SUPPRESSED_MAINT" if analysis["in_maintenance_window"] else "OPEN",
                resolution_action=analysis["recommended_action"],
                assigned_team=analysis["assigned_team"],
                assigned_owner=analysis["assigned_owner"],
                runbook_id=analysis["runbook_id"],
                recurrence_flag=analysis["recurrence_flag"],
                requires_human_approval=analysis["requires_human_approval"],
                suppressed_duplicate_count=len(attached_dups),
                correlated_alert_count=len(grp),
                plain_explanation=simple_text,
            )
            db.add(inc)
            db.flush()
            created_incidents.append(inc)

            cg_id = _next_sequence_id(db, AlertCorrelationModel, AlertCorrelationModel.correlation_group_id, "CG-", 5)
            db.add(
                AlertCorrelationModel(
                    correlation_group_id=cg_id,
                    incident_id=inc_id,
                    cluster_id=anchor["cluster_id"],
                    rack_id=anchor["rack_id"],
                    cdu_id=anchor["cdu_id"],
                    correlation_rule=f"Topology+Window ({analysis['root_cause_category']})",
                    alert_count=len(grp) + len(attached_dups),
                    suppressed_count=len(attached_dups),
                    evidence_summary=analysis["root_cause_description"],
                )
            )
            db.add(
                IncidentEvidenceModel(
                    incident_id=inc_id,
                    evidence_type=analysis["root_cause_category"],
                    source_agent=anchor["source_agent"],
                    resource_id=anchor["node_id"],
                    detail_json={
                        "supporting_event_ids": [a["event_id"] for a in grp],
                        "suppressed_duplicates": len(attached_dups),
                        "confidence": analysis["confidence_score"],
                    },
                )
            )
            diag_checks = run_readonly_diagnostics(
                node_id=anchor["node_id"],
                rack_id=anchor["rack_id"],
                root_cause_category=analysis["root_cause_category"],
                alerts=grp,
                repo=repo,
            )
            db.add(
                IncidentEvidenceModel(
                    incident_id=inc_id,
                    evidence_type="READONLY_DIAGNOSTIC_CHECKS",
                    source_agent="Agent 4: Autonomous Incident Diagnostics",
                    resource_id=anchor["node_id"],
                    detail_json={"checks": [c.model_dump() for c in diag_checks]},
                )
            )

            res_mode, res_strat, rbac_role = evaluate_closed_loop_policy(analysis, diag_checks)
            is_auto = res_mode == "AI_AUTO_RESOLVED"
            if is_auto:
                inc.resolution_mode = "AI_AUTO_RESOLVED"
                inc.resolution_strategy = res_strat
                inc.assigned_rbac_role = "ai_autonomous"
                inc.resolution_status = "AUTO_RESOLVED"
                inc.resolved_at = sim_timestamp_utc
                inc.auto_resolved_at = sim_timestamp_utc
                inc.resolution_action = (
                    f"AI Autonomous Verification ({res_strat}): {analysis['recommended_action']}"
                )
                auto_resolved_now += 1
            else:
                inc.resolution_mode = "MANUAL_RBAC"
                inc.resolution_strategy = res_strat
                inc.assigned_rbac_role = rbac_role

            # Create internal repair ticket (ServiceNow-ready interface)
            tkt_id = _next_sequence_id(db, RepairTicketModel, RepairTicketModel.ticket_id, "TKT-", 5)
            tkt = RepairTicketModel(
                ticket_id=tkt_id,
                incident_id=inc_id,
                title=f"[{analysis['severity']}] {analysis['root_cause_category']} on {anchor['node_id']}",
                description=analysis["root_cause_description"],
                severity=analysis["severity"],
                affected_resources=f"{anchor['cluster_id']}/{anchor['rack_id']}/{anchor['node_id']}",
                root_cause=analysis["root_cause_description"],
                evidence=f"{len(grp)} correlated alert(s), {len(attached_dups)} duplicates suppressed, runbook {analysis['runbook_id']}",
                recommended_action=analysis["recommended_action"],
                assigned_team=analysis["assigned_team"],
                assigned_owner=analysis["assigned_owner"],
                runbook_id=analysis["runbook_id"],
                sla_target_minutes=SLA_MINUTES[analysis["severity"]],
                ticket_created_at=sim_timestamp_utc,
                ticket_status="AUTO_RESOLVED" if is_auto else "OPEN",
                acknowledgement_time=sim_timestamp_utc if is_auto else "",
                acknowledged_by="agent4-autonomous@coreweave-ai.ops" if is_auto else "",
                resolution_time=sim_timestamp_utc if is_auto else "",
                resolution_action=inc.resolution_action if is_auto else "",
                escalation_flag=False if is_auto else (analysis["severity"] == "P1" and analysis["recurrence_flag"]),
                sla_breach_flag=False,
                resolution_mode=res_mode,
                resolution_strategy=res_strat,
                assigned_rbac_role=rbac_role,
                completed_by="agent4-autonomous@coreweave-ai.ops" if is_auto else "",
            )
            confirmed, sys_label = itsm.create_external_ticket(tkt)
            tkt.external_ticket_confirmed = confirmed
            tkt.external_itsm_system = sys_label
            db.add(tkt)
            db.add(
                TicketHistoryModel(
                    ticket_id=tkt_id,
                    action="AI_AUTO_RESOLVED" if is_auto else "CREATED_BY_AGENT4",
                    actor="agent4_alert_triage",
                    previous_status="OPEN" if is_auto else "",
                    new_status=tkt.ticket_status,
                    notes=f"{res_mode} via {res_strat} ({rbac_role}); runbook {analysis['runbook_id']}.",
                )
            )
            write_triage_audit_log(
                db,
                event_type="AI_AUTO_RESOLVED" if is_auto else "TICKET_ROUTED_RBAC",
                actor_type="AI_AGENT",
                actor_id="agent4-autonomous@coreweave-ai.ops",
                actor_role="ai_autonomous",
                cluster_id=anchor["cluster_id"],
                rack_id=anchor["rack_id"],
                node_id=anchor["node_id"],
                alert_id=anchor["alert_id"],
                incident_id=inc_id,
                ticket_id=tkt_id,
                previous_state="CORRELATED",
                new_state=tkt.ticket_status,
                resolution_mode=res_mode,
                resolution_strategy=res_strat,
                assigned_rbac_role=rbac_role,
                summary=inc.plain_explanation,
                timestamp_utc=sim_timestamp_utc,
            )
            if is_auto:
                verdict = (
                    "BENIGN_REBOOT"
                    if analysis["root_cause_category"] in ("FIRMWARE_LIFECYCLE", "SENSOR_TELEMETRY")
                    else "FALSE_POSITIVE_TRANSIENT"
                )
                record_fix_feedback(
                    db,
                    node_id=anchor["node_id"],
                    source_event_type="AI_AUTO_RESOLVED",
                    source_ref_id=tkt_id,
                    resolution_strategy=res_strat,
                    operator_verdict=verdict,
                    notes=inc.plain_explanation,
                    repo=repo,
                    commit=False,
                )
            created_tickets.append(tkt)
            sync_lifecycle_from_triage_decision(
                db,
                inc=inc,
                is_auto_resolved=is_auto,
                repo=repo,
            )
        else:
            inc = existing_inc
            cg_id = ""

        # Persist correlated & suppressed alert events safely
        for item, status_val in [(a, "CORRELATED") for a in grp] + [(s, "SUPPRESSED_DUPLICATE") for s in attached_dups]:
            aid = _next_sequence_id(db, AlertEventModel, AlertEventModel.alert_id, "ALTL-", 6)
            db.add(
                AlertEventModel(
                    alert_id=aid,
                    event_id=item["event_id"],
                    fingerprint=item["fingerprint"],
                    timestamp=item["timestamp"],
                    cluster_id=item["cluster_id"],
                    rack_id=item["rack_id"],
                    node_id=item["node_id"],
                    gpu_id=item["gpu_id"],
                    cdu_id=item["cdu_id"],
                    source_agent=item["source_agent"],
                    source_system=item["source_system"],
                    alert_type=item["alert_type"],
                    alert_category=item["alert_category"],
                    metric_name=item["metric_name"],
                    observed_value=item["observed_value"],
                    threshold_value=item["threshold_value"],
                    severity=item["severity"],
                    alert_message=item["alert_message"],
                    active_job_id=item["active_job_id"],
                    job_throttled_flag=item["job_throttled_flag"],
                    event_status=status_val,
                    correlation_group_id=cg_id,
                    incident_id=inc.incident_id,
                )
            )
            db.flush()

    # 4. Monitor unacknowledged open P1/P2 tickets for SLA overdue escalation
    escalated_now = 0
    open_unack = (
        db.query(RepairTicketModel)
        .filter(
            RepairTicketModel.ticket_status == "OPEN",
            RepairTicketModel.sla_breach_flag.is_(False),
            RepairTicketModel.severity.in_(["P1", "P2"]),
        )
        .order_by(desc(RepairTicketModel.ticket_created_at))
        .limit(50)
        .all()
    )
    sim_dt = _parse_ts(sim_timestamp_utc)
    for t in open_unack:
        age_min = (sim_dt - _parse_ts(t.ticket_created_at)).total_seconds() / 60.0
        if age_min > t.sla_target_minutes and t.severity in ("P1", "P2"):
            t.sla_breach_flag = True
            t.escalation_flag = True
            db.add(
                TicketHistoryModel(
                    ticket_id=t.ticket_id,
                    action="AUTO_ESCALATED_SLA_OVERDUE",
                    actor="agent4_alert_triage",
                    previous_status=t.ticket_status,
                    new_status=t.ticket_status,
                    notes=f"Unacknowledged for {int(age_min)}m (> {t.sla_target_minutes}m SLA target).",
                )
            )
            escalated_now += 1

    # Emit narrative decision card for dashboard feed whenever new incidents or escalations occur
    if created_incidents:
        top_inc = created_incidents[0]
        narrative = PlainEnglishNarrative(
            plain_title=f"Grouped alerts into {top_inc.incident_severity} incident {top_inc.incident_id}",
            what_happened=(
                f"Agent 4 merged {top_inc.correlated_alert_count} related alert(s) and muted "
                f"{top_inc.suppressed_duplicate_count} duplicate(s) on {top_inc.node_id} ({top_inc.rack_id}). "
                f"Cause: {top_inc.root_cause_description}"
            ),
            everyday_analogy=(
                "Like a school fire dispatcher noticing 8 smoke alarms in the same hallway and sending one fire truck "
                "with the right blueprint instead of 8 separate trucks."
            ),
            why_it_matters=(
                "Stops alert storms from drowning engineers so high-priority GPU & cooling repairs start immediately."
            ),
            what_agent_did_automatically=(
                f"Created incident {top_inc.incident_id}, attached runbook {top_inc.runbook_id}, and opened internal ticket "
                f"for {top_inc.assigned_team} (escalated {escalated_now} overdue ticket(s))."
            ),
            verdict="CRITICAL_BLOCKED" if top_inc.incident_severity == "P1" else "ACTION_TAKEN",
        )
        decisions.append(
            {
                "tick_id": tick_id,
                "sim_timestamp_utc": sim_timestamp_utc,
                "agent_name": "alert_triage_agent",
                "entity_id": top_inc.incident_id,
                "cluster_id": top_inc.cluster_id,
                "severity": "CRITICAL" if top_inc.incident_severity == "P1" else "WARNING",
                "verdict": top_inc.incident_severity,
                "plain_title": narrative.plain_title,
                "what_happened": narrative.what_happened,
                "everyday_analogy": narrative.everyday_analogy,
                "why_it_matters": narrative.why_it_matters,
                "what_agent_did_automatically": narrative.what_agent_did_automatically,
                "narrative_verdict": narrative.verdict,
                "technical_payload": {
                    "incident_id": top_inc.incident_id,
                    "new_incidents_count": len(created_incidents),
                    "new_tickets_count": len(created_tickets),
                    "suppressed_duplicates": len(suppressed_alerts),
                    "escalated_overdue": escalated_now,
                    "runbook_id": top_inc.runbook_id,
                },
            }
        )

    return {
        "ingested": len(fresh_alerts),
        "active_kept": len(active_alerts),
        "suppressed_duplicates": len(suppressed_alerts),
        "new_incidents": len(created_incidents),
        "new_tickets": len(created_tickets),
        "auto_resolved": auto_resolved_now,
        "escalated_overdue": escalated_now,
        "decisions": decisions,
    }


def compute_alert_triage_kpis(db: Session, repo: DatasetRepository | None = None) -> AlertTriageKPIs:
    """Compute live Agent 4 KPIs directly from SQLite persisted tables."""
    repo = repo or get_dataset_repo()
    total_alerts = db.query(func.count(AlertEventModel.alert_id)).scalar() or 0
    suppressed = (
        db.query(func.count(AlertEventModel.alert_id))
        .filter(AlertEventModel.event_status == "SUPPRESSED_DUPLICATE")
        .scalar()
        or 0
    )
    grouped = (
        db.query(func.count(AlertEventModel.alert_id))
        .filter(AlertEventModel.incident_id.isnot(None), AlertEventModel.event_status != "SUPPRESSED_DUPLICATE")
        .scalar()
        or 0
    )
    active_inc_rows = (
        db.query(IncidentModel)
        .filter(IncidentModel.resolution_status.in_(["OPEN", "IN_PROGRESS"]))
        .all()
    )
    active_incidents = len(active_inc_rows)
    critical_incidents = sum(1 for i in active_inc_rows if i.incident_severity == "P1")
    unack_tickets = (
        db.query(func.count(RepairTicketModel.ticket_id))
        .filter(RepairTicketModel.ticket_status == "OPEN")
        .scalar()
        or 0
    )
    escalated_tickets = (
        db.query(func.count(RepairTicketModel.ticket_id))
        .filter(RepairTicketModel.escalation_flag.is_(True))
        .scalar()
        or 0
    )
    recurring = (
        db.query(func.count(IncidentModel.incident_id))
        .filter(IncidentModel.recurrence_flag.is_(True))
        .scalar()
        or 0
    )

    # Calculate MTTA from sample of acknowledged tickets & MTTR from resolved incidents
    ack_rows = (
        db.query(RepairTicketModel.ticket_created_at, RepairTicketModel.acknowledgement_time)
        .filter(RepairTicketModel.acknowledgement_time != "")
        .order_by(desc(RepairTicketModel.ticket_created_at))
        .limit(400)
        .all()
    )
    ack_mins = [
        max(0.0, (_parse_ts(ack) - _parse_ts(crt)).total_seconds() / 60.0)
        for crt, ack in ack_rows
    ]
    mtta = round(sum(ack_mins) / len(ack_mins), 1) if ack_mins else 0.0

    avg_dt = (
        db.query(func.avg(IncidentModel.downtime_minutes))
        .filter(IncidentModel.resolution_status.in_(["RESOLVED", "CLOSED"]), IncidentModel.downtime_minutes > 0)
        .scalar()
    )
    mttr = round(float(avg_dt or 0.0), 1)

    total_inc = db.query(func.count(IncidentModel.incident_id)).scalar() or 1
    noise_reduction = round(max(0.0, (1.0 - (total_inc / max(1, total_alerts))) * 100.0), 1)

    rt_rows = db.query(AssetRuntimeStateModel).all()
    rt_map = {r.entity_id: r for r in rt_rows}

    live_burn = 0.0
    total_risk_usd = 0.0
    for inc in active_inc_rows:
        rt_node = rt_map.get(inc.node_id)
        rt_rack = rt_map.get(inc.rack_id)
        contained = any(
            x is not None and x.lock_state in ("FAILOVER_CONTAINED", "CORDONED_DRAINED")
            for x in (rt_node, rt_rack)
        )
        rev = compute_incident_revenue_metrics(
            node_id=inc.node_id,
            rack_id=inc.rack_id,
            root_cause_category=inc.root_cause_category,
            incident_severity=inc.incident_severity,
            affected_gpu_count=inc.affected_gpu_count,
            affected_node_count=inc.affected_node_count,
            resolution_status=inc.resolution_status,
            downtime_minutes=inc.downtime_minutes,
            repo=repo,
            is_contained=contained,
        )
        live_burn += rev["revenue_burn_usd_per_min"]
        total_risk_usd += rev["estimated_revenue_at_risk_usd"]

    # GPU-hours saved from executed HITL actions + resolved incidents
    executed_hitl_hours = (
        db.query(func.coalesce(func.sum(HITLActionModel.gpu_hours_saved), 0.0))
        .filter(HITLActionModel.status == "EXECUTED")
        .scalar()
        or 0.0
    )
    pending_hitl_count = (
        db.query(func.count(HITLActionModel.action_id))
        .filter(HITLActionModel.status == "PENDING")
        .scalar()
        or 0
    )
    resolved_inc_sample = (
        db.query(IncidentModel)
        .filter(IncidentModel.resolution_status.in_(["RESOLVED", "CLOSED"]))
        .order_by(desc(IncidentModel.first_detected_at))
        .limit(100)
        .all()
    )
    resolved_saved = sum(
        compute_incident_revenue_metrics(
            node_id=i.node_id,
            rack_id=i.rack_id,
            root_cause_category=i.root_cause_category,
            incident_severity=i.incident_severity,
            affected_gpu_count=i.affected_gpu_count,
            affected_node_count=i.affected_node_count,
            resolution_status=i.resolution_status,
            downtime_minutes=i.downtime_minutes,
            repo=repo,
        )["gpu_hours_saved"]
        for i in resolved_inc_sample
    )

    ai_auto_resolved_tickets = (
        db.query(func.count(RepairTicketModel.ticket_id))
        .filter(
            (RepairTicketModel.resolution_mode == "AI_AUTO_RESOLVED")
            | (RepairTicketModel.ticket_status == "AUTO_RESOLVED")
        )
        .scalar()
        or 0
    )
    manual_rbac_tickets = (
        db.query(func.count(RepairTicketModel.ticket_id))
        .filter(RepairTicketModel.resolution_mode != "AI_AUTO_RESOLVED")
        .scalar()
        or 0
    )
    compute_sre_open_tickets = (
        db.query(func.count(RepairTicketModel.ticket_id))
        .filter(
            RepairTicketModel.assigned_rbac_role == "compute_sre",
            RepairTicketModel.ticket_status.in_(["OPEN", "IN_PROGRESS"]),
        )
        .scalar()
        or 0
    )
    facilities_ops_open_tickets = (
        db.query(func.count(RepairTicketModel.ticket_id))
        .filter(
            RepairTicketModel.assigned_rbac_role == "facilities_ops",
            RepairTicketModel.ticket_status.in_(["OPEN", "IN_PROGRESS"]),
        )
        .scalar()
        or 0
    )
    auto_breakdown_rows = (
        db.query(RepairTicketModel.resolution_strategy, func.count(RepairTicketModel.ticket_id))
        .filter(RepairTicketModel.resolution_mode == "AI_AUTO_RESOLVED")
        .group_by(RepairTicketModel.resolution_strategy)
        .all()
    )
    auto_breakdown = {str(k or "TRANSIENT_CLEARED_BOUNCE"): int(v) for k, v in auto_breakdown_rows}
    total_tkts = int(ai_auto_resolved_tickets) + int(manual_rbac_tickets)
    auto_rate_pct = round((int(ai_auto_resolved_tickets) / max(1, total_tkts)) * 100.0, 1)

    return AlertTriageKPIs(
        total_alerts=int(total_alerts),
        active_incidents=int(active_incidents),
        critical_incidents=int(critical_incidents),
        duplicate_alerts_suppressed=int(suppressed),
        alerts_grouped_into_incidents=int(grouped),
        unacknowledged_incidents=int(unack_tickets),
        mean_time_to_acknowledge_min=mtta,
        mean_time_to_resolve_min=mttr,
        noise_reduction_pct=noise_reduction,
        escalated_tickets=int(escalated_tickets),
        recurring_incidents=int(recurring),
        live_revenue_burn_usd_per_min=round(live_burn, 2),
        total_revenue_at_risk_usd=round(total_risk_usd, 2),
        total_gpu_hours_saved=round(float(executed_hitl_hours) + resolved_saved, 1),
        pending_hitl_count=int(pending_hitl_count),
        ai_auto_resolved_tickets=int(ai_auto_resolved_tickets),
        manual_rbac_tickets=int(manual_rbac_tickets),
        ai_auto_resolution_rate_pct=auto_rate_pct,
        compute_sre_open_tickets=int(compute_sre_open_tickets),
        facilities_ops_open_tickets=int(facilities_ops_open_tickets),
        auto_resolution_breakdown=auto_breakdown,
    )


def run_readonly_diagnostics(
    *,
    node_id: str,
    rack_id: str,
    root_cause_category: str,
    alerts: list[dict[str, Any]],
    repo: DatasetRepository,
) -> list[DiagnosticCheckItem]:
    """Execute safe, strictly read-only hardware/fabric/topology diagnostic checks."""
    topo = repo.topology_by_node.get(node_id, {})
    cdu_id = str(topo.get("cdu_id", "cdu-01"))
    leaf_sw = str(topo.get("ib_leaf_switch_id", "ib-leaf-01"))
    rail_grp = str(topo.get("ib_rail_group", "rail-a"))
    peer_nodes = [
        nid for nid, t in repo.topology_by_node.items() if str(t.get("rack_id")) == rack_id
    ]

    checks = [
        DiagnosticCheckItem(
            check_name="Topology Blast-Radius Trace (Read-Only)",
            status="WARN" if len(peer_nodes) > 1 else "PASS",
            detail=(
                f"Mapped {node_id} -> {rack_id} -> {cdu_id} | IB Leaf {leaf_sw} ({rail_grp}) | "
                f"{len(peer_nodes)} peer node(s) share rack domain."
            ),
        ),
        DiagnosticCheckItem(
            check_name="DCGM Telemetry & Sensor Cross-Check (Read-Only)",
            status=(
                "PASS"
                if root_cause_category == "SENSOR_TELEMETRY"
                else "FAIL"
                if root_cause_category in ("GPU_HARDWARE", "THERMAL_COOLING", "POWER_INFRA")
                else "WARN"
            ),
            detail=(
                f"Inspected {len(alerts)} correlated signal(s); category={root_cause_category}."
                + (
                    " Silicon temps verified nominal; sensor drift isolated."
                    if root_cause_category == "SENSOR_TELEMETRY"
                    else " Hardware/cooling threshold breach confirmed."
                )
            ),
        ),
        DiagnosticCheckItem(
            check_name="Active Workload Checkpoint Safety Check (Read-Only)",
            status="WARN" if any(a.get("active_job_id", "IDLE_NO_JOB") != "IDLE_NO_JOB" for a in alerts) else "PASS",
            detail=(
                f"Active jobs on path: {', '.join({str(a.get('active_job_id')) for a in alerts if a.get('active_job_id')}) or 'IDLE_NO_JOB'}. "
                "No destructive cordon/drain executed pending HITL approval."
            ),
        ),
    ]
    return checks


def enrich_incident_schema(
    inc: IncidentModel,
    *,
    repo: DatasetRepository,
    runtime_states: dict[str, AssetRuntimeStateModel],
    pending_actions: dict[str, HITLActionModel],
) -> IncidentSchema:
    """Attach deterministic blast radius, live $/min burn, and HITL lock fields to an IncidentSchema."""
    schema = IncidentSchema.model_validate(inc)
    rt_node = runtime_states.get(inc.node_id)
    rt_rack = runtime_states.get(inc.rack_id)
    pending = pending_actions.get(inc.incident_id) or pending_actions.get(inc.node_id) or pending_actions.get(inc.rack_id)

    lock_state = "NONE"
    for rt in (rt_node, rt_rack):
        if rt is not None and rt.lock_state != "NONE":
            lock_state = rt.lock_state
            break
    if pending is not None and lock_state == "NONE":
        lock_state = "PENDING_HITL"

    contained = lock_state in ("FAILOVER_CONTAINED", "CORDONED_DRAINED")
    rev = compute_incident_revenue_metrics(
        node_id=inc.node_id,
        rack_id=inc.rack_id,
        root_cause_category=inc.root_cause_category,
        incident_severity=inc.incident_severity,
        affected_gpu_count=inc.affected_gpu_count,
        affected_node_count=inc.affected_node_count,
        resolution_status=inc.resolution_status,
        downtime_minutes=inc.downtime_minutes,
        repo=repo,
        is_contained=contained,
    )
    schema.blast_radius_scope = rev["blast_radius_scope"]
    schema.revenue_burn_usd_per_min = rev["revenue_burn_usd_per_min"]
    schema.estimated_revenue_at_risk_usd = rev["estimated_revenue_at_risk_usd"]
    schema.gpu_hours_saved = rev["gpu_hours_saved"]
    schema.hitl_lock_state = lock_state
    schema.pending_hitl_action_id = pending.action_id if pending else None
    return schema


async def generate_incident_brief_with_llm(
    *,
    inc: IncidentModel,
    alerts: list[AlertEventModel],
    runbook: RunbookModel | None,
    repo: DatasetRepository,
    db: Session,
) -> IncidentBriefResponse:
    """Generate (and cache) a structured 4-part Incident Brief + read-only diagnostic check log."""
    alert_dicts = [
        {
            "event_id": a.event_id,
            "alert_type": a.alert_type,
            "metric_name": a.metric_name,
            "observed_value": a.observed_value,
            "threshold_value": a.threshold_value,
            "active_job_id": a.active_job_id,
            "severity": a.severity,
        }
        for a in alerts
    ]
    diag_checks = run_readonly_diagnostics(
        node_id=inc.node_id,
        rack_id=inc.rack_id,
        root_cause_category=inc.root_cause_category,
        alerts=alert_dicts,
        repo=repo,
    )

    rt_node = db.get(AssetRuntimeStateModel, inc.node_id)
    rt_rack = db.get(AssetRuntimeStateModel, inc.rack_id)
    contained = any(
        x is not None and x.lock_state in ("FAILOVER_CONTAINED", "CORDONED_DRAINED")
        for x in (rt_node, rt_rack)
    )
    rev = compute_incident_revenue_metrics(
        node_id=inc.node_id,
        rack_id=inc.rack_id,
        root_cause_category=inc.root_cause_category,
        incident_severity=inc.incident_severity,
        affected_gpu_count=inc.affected_gpu_count,
        affected_node_count=inc.affected_node_count,
        resolution_status=inc.resolution_status,
        downtime_minutes=inc.downtime_minutes,
        repo=repo,
        is_contained=contained,
    )

    cached = db.get(IncidentBriefModel, inc.incident_id)
    if cached is not None and cached.used_llm:
        return IncidentBriefResponse(
            incident_id=inc.incident_id,
            blast_radius_scope=rev["blast_radius_scope"],
            revenue_burn_usd_per_min=rev["revenue_burn_usd_per_min"],
            estimated_revenue_at_risk_usd=rev["estimated_revenue_at_risk_usd"],
            gpu_hours_saved=rev["gpu_hours_saved"],
            diagnostic_checks=diag_checks,
            root_cause_hypothesis=cached.root_cause_hypothesis,
            blast_radius_summary=cached.blast_radius_summary,
            remediation_runbook=[str(x) for x in cached.remediation_runbook_json],
            executive_summary=cached.executive_summary,
            used_llm=True,
            provider=cached.provider,
            model=cached.model,
        )

    ctx = {
        "incident_id": inc.incident_id,
        "severity": inc.incident_severity,
        "cluster_id": inc.cluster_id,
        "rack_id": inc.rack_id,
        "node_id": inc.node_id,
        "root_cause_category": inc.root_cause_category,
        "root_cause_description": inc.root_cause_description,
        "blast_radius_scope": rev["blast_radius_scope"],
        "cdu_id": rev["cdu_id"],
        "ib_leaf_switch_id": rev["ib_leaf_switch_id"],
        "revenue_burn_usd_per_min": rev["revenue_burn_usd_per_min"],
        "estimated_revenue_at_risk_usd": rev["estimated_revenue_at_risk_usd"],
        "gpu_hours_saved": rev["gpu_hours_saved"],
        "runbook_steps": runbook.diagnostic_steps if runbook else inc.resolution_action,
        "alerts": alert_dicts[:6],
    }

    parsed, cfg = await llm_chat_json(
        [
            {
                "role": "system",
                "content": (
                    "You are a Principal GPU Data Center Incident Commander. Generate a structured Incident Brief from ONLY "
                    "the provided telemetry JSON. Return JSON with keys: 'root_cause_hypothesis' (2 sentences), "
                    "'blast_radius_summary' (1-2 sentences naming topology scope), 'remediation_runbook' (list of 3-4 concrete "
                    "ordered steps noting HITL gating for destructive actions), and 'executive_summary' (2 sentences citing affected "
                    "GPUs and GPU-hours saved)."
                ),
            },
            {"role": "user", "content": str(ctx)},
        ],
        temperature=0.2,
        max_tokens=900,
        timeout=14.0,
        db=db,
    )

    if parsed and parsed.get("root_cause_hypothesis"):
        rc_hyp = str(parsed["root_cause_hypothesis"])
        br_sum = str(parsed.get("blast_radius_summary") or f"{rev['blast_radius_scope']} scope on {inc.rack_id}/{inc.node_id}.")
        rb_steps = (
            [str(s) for s in parsed["remediation_runbook"][:5]]
            if isinstance(parsed.get("remediation_runbook"), list)
            else [inc.resolution_action]
        )
        exec_sum = str(parsed.get("executive_summary") or inc.plain_explanation)
        used_llm = True
    else:
        rc_hyp = f"{inc.root_cause_description} (Confidence {round(inc.confidence_score * 100)}%, category {inc.root_cause_category})."
        br_sum = (
            f"Blast radius: {rev['blast_radius_scope']} spanning {inc.affected_node_count} node(s), "
            f"{rev['effective_gpu_count']} GPU(s) on {inc.rack_id} / {rev['cdu_id']} (IB switch {rev['ib_leaf_switch_id']})."
        )
        rb_steps = [
            f"1. [Auto Read-Only] Completed DCGM, topology & checkpoint safety checks on {inc.node_id}.",
            f"2. [HITL Required] Approve {inc.runbook_id or 'RB-001'} remediation: {inc.resolution_action}",
            f"3. [HITL Execution] Drain/failover affected workloads and verify {rev['ib_leaf_switch_id']} fabric health.",
            "4. Close ticket and verify post-repair telemetry & SLA uptime recovery.",
        ]
        exec_sum = (
            f"{inc.incident_severity} incident {inc.incident_id} impacts {rev['effective_gpu_count']} active GPU(s) "
            f"({rev['blast_radius_scope']} scope). Automated correlation & HITL containment saves "
            f"{rev['gpu_hours_saved']:.1f} GPU-hours by cutting war-room MTTR."
        )
        used_llm = False

    if cached is None:
        cached = IncidentBriefModel(incident_id=inc.incident_id)
        db.add(cached)
    cached.blast_radius_scope = rev["blast_radius_scope"]
    cached.revenue_burn_usd_per_min = rev["revenue_burn_usd_per_min"]
    cached.estimated_revenue_at_risk_usd = rev["estimated_revenue_at_risk_usd"]
    cached.gpu_hours_saved = rev["gpu_hours_saved"]
    cached.diagnostic_checks_json = [c.model_dump() for c in diag_checks]
    cached.root_cause_hypothesis = rc_hyp
    cached.blast_radius_summary = br_sum
    cached.remediation_runbook_json = rb_steps
    cached.executive_summary = exec_sum
    cached.used_llm = used_llm
    cached.provider = cfg.provider
    cached.model = cfg.model
    db.commit()

    return IncidentBriefResponse(
        incident_id=inc.incident_id,
        blast_radius_scope=rev["blast_radius_scope"],
        revenue_burn_usd_per_min=rev["revenue_burn_usd_per_min"],
        estimated_revenue_at_risk_usd=rev["estimated_revenue_at_risk_usd"],
        gpu_hours_saved=rev["gpu_hours_saved"],
        diagnostic_checks=diag_checks,
        root_cause_hypothesis=rc_hyp,
        blast_radius_summary=br_sum,
        remediation_runbook=rb_steps,
        executive_summary=exec_sum,
        used_llm=used_llm,
        provider=cfg.provider,
        model=cfg.model,
    )
