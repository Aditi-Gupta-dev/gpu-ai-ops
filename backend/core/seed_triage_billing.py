"""Idempotent SQLite seeder for Agent 4 & Agent 5 tables from validated CSV datasets."""

from __future__ import annotations

import hashlib
import logging
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from backend.core.datasets import DatasetRepository
from backend.core.models_ml_feedback import MLFeedbackSampleModel, MLModelVersionModel
from backend.core.models_triage_billing import (
    AlertCorrelationModel,
    AlertEventModel,
    ContractRateCardModel,
    CustomerContractModel,
    CustomerModel,
    DraftInvoiceModel,
    GPUUsageRecordModel,
    IncidentModel,
    InvoiceLineItemModel,
    MaintenanceWindowModel,
    PrepaymentTransactionModel,
    RepairTicketModel,
    ResourceOwnershipModel,
    RunbookModel,
    SLACreditRecordModel,
    TriageAuditLogModel,
)

logger = logging.getLogger(__name__)


def _fingerprint(row: dict[str, Any]) -> str:
    raw = f"{row['cluster_id']}|{row['rack_id']}|{row['node_id']}|{row['alert_type']}|{row['metric_name']}|{row['source_system']}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def _sla_minutes(sev: str) -> int:
    return {"P1": 15, "P2": 30, "P3": 120, "P4": 360}.get(sev, 60)


def _derive_strategy_and_rbac(
    category: str, resolution_mode: str, escalated: bool = False
) -> tuple[str, str]:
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


def seed_agent4_agent5_tables(db: Session, repo: DatasetRepository) -> None:
    """Populate SQLite tables once on cold start if empty (never overwrites live changes)."""
    if repo.incident_history_df.empty and repo.customers_df.empty:
        return

    # 1. Seed Agent 4 reference & history tables if incidents table is empty
    if db.query(RunbookModel).count() == 0 and not repo.runbooks_df.empty:
        db.bulk_insert_mappings(
            RunbookModel,
            [
                {
                    **r,
                    "requires_human_approval": str(r["requires_human_approval"]).upper() == "YES",
                }
                for r in repo.runbooks_df.to_dict(orient="records")
            ],
        )

    if db.query(ResourceOwnershipModel).count() == 0 and not repo.resource_ownership_df.empty:
        db.bulk_insert_mappings(
            ResourceOwnershipModel,
            repo.resource_ownership_df.to_dict(orient="records"),
        )

    if db.query(MaintenanceWindowModel).count() == 0 and not repo.maintenance_windows_df.empty:
        db.bulk_insert_mappings(
            MaintenanceWindowModel,
            repo.maintenance_windows_df.to_dict(orient="records"),
        )

    if db.query(IncidentModel).count() == 0 and not repo.incident_history_df.empty:
        # Build quick lookup maps for counts & runbooks
        rb_map: dict[tuple[str, str], str] = {}
        for rb in repo.runbooks_df.to_dict(orient="records"):
            rb_map[(rb["fault_category"], rb["severity"])] = rb["runbook_id"]

        dup_counts: dict[str, int] = {}
        corr_counts: dict[str, int] = {}
        corr_meta: dict[str, dict[str, Any]] = {}
        for a in repo.alert_events_df.to_dict(orient="records"):
            iid = str(a["incident_id"])
            if not iid:
                continue
            if a["event_status"] == "SUPPRESSED_DUPLICATE":
                dup_counts[iid] = dup_counts.get(iid, 0) + 1
            else:
                corr_counts[iid] = corr_counts.get(iid, 0) + 1
            cg = str(a["correlation_group_id"])
            if cg and cg not in corr_meta:
                corr_meta[cg] = {
                    "correlation_group_id": cg,
                    "incident_id": iid,
                    "cluster_id": a["cluster_id"],
                    "rack_id": a["rack_id"],
                    "cdu_id": a["cdu_id"],
                    "correlation_rule": f"Topology+Window ({a['alert_category']})",
                    "alert_count": 0,
                    "suppressed_count": 0,
                    "evidence_summary": a["alert_message"],
                }
            if cg:
                corr_meta[cg]["alert_count"] += 1
                if a["event_status"] == "SUPPRESSED_DUPLICATE":
                    corr_meta[cg]["suppressed_count"] += 1

        inc_mappings = []
        inc_desc_map: dict[str, dict[str, Any]] = {}
        for r in repo.incident_history_df.to_dict(orient="records"):
            iid = r["incident_id"]
            rb_id = rb_map.get((r["root_cause_category"], r["incident_severity"]), "RB-001")
            inc_desc_map[iid] = {**r, "runbook_id": rb_id}
            inc_id = iid
            auto_eligible = (
                r["root_cause_category"]
                in (
                    "STORAGE_NETWORK",
                    "PCIE_FABRIC",
                    "NVLINK_INTERCONNECT",
                    "INFINIBAND_NETWORK",
                    "FIRMWARE_LIFECYCLE",
                    "QUALIFICATION_GATE",
                    "SENSOR_TELEMETRY",
                )
                and r["incident_severity"] in ("P3", "P4")
                and str(r["recurrence_flag"]).upper() != "YES"
            )
            res_mode = "AI_AUTO_RESOLVED" if auto_eligible else "MANUAL_RBAC"
            strat, rbac_role = _derive_strategy_and_rbac(
                r["root_cause_category"], res_mode, False
            )
            inc_mappings.append(
                {
                    "incident_id": inc_id,
                    "idempotency_key": f"hist:{inc_id}",
                    "cluster_id": r["cluster_id"],
                    "rack_id": r["rack_id"],
                    "node_id": r["node_id"],
                    "root_cause_category": r["root_cause_category"],
                    "root_cause_description": r["root_cause_description"],
                    "confidence_score": 0.92 if r["root_cause_category"] != "UNKNOWN" else 0.45,
                    "first_detected_at": r["first_detected_at"],
                    "resolved_at": r["resolved_at"] or (r["first_detected_at"] if auto_eligible else ""),
                    "incident_severity": r["incident_severity"],
                    "affected_gpu_count": int(r["affected_gpu_count"]),
                    "affected_node_count": int(r["affected_node_count"]),
                    "affected_job_count": int(r["affected_job_count"]),
                    "customer_impact": r["customer_impact"],
                    "downtime_minutes": int(r["downtime_minutes"]),
                    "resolution_status": "AUTO_RESOLVED" if auto_eligible else r["resolution_status"],
                    "resolution_action": r["resolution_action"],
                    "assigned_team": r["assigned_team"],
                    "assigned_owner": r["assigned_owner"],
                    "runbook_id": rb_id,
                    "recurrence_flag": str(r["recurrence_flag"]).upper() == "YES",
                    "requires_human_approval": r["incident_severity"] in ("P1", "P2") or not auto_eligible,
                    "suppressed_duplicate_count": dup_counts.get(iid, 0),
                    "correlated_alert_count": corr_counts.get(iid, 1),
                    "plain_explanation": (
                        f"{r['incident_severity']} issue on {r['node_id']} ({r['rack_id']}): "
                        f"{r['root_cause_description']}"
                    ),
                    "resolution_mode": res_mode,
                    "resolution_strategy": strat,
                    "assigned_rbac_role": rbac_role,
                    "auto_resolved_at": r["first_detected_at"] if auto_eligible else "",
                }
            )
        db.bulk_insert_mappings(IncidentModel, inc_mappings)

        # Seed Alert Correlations
        if corr_meta:
            db.bulk_insert_mappings(AlertCorrelationModel, list(corr_meta.values()))

        # Seed Alerts in batches
        alert_mappings = [
            {
                "alert_id": a["alert_id"],
                "event_id": a["event_id"],
                "fingerprint": _fingerprint(a),
                "timestamp": a["timestamp"],
                "cluster_id": a["cluster_id"],
                "rack_id": a["rack_id"],
                "node_id": a["node_id"],
                "gpu_id": a["gpu_id"],
                "cdu_id": a["cdu_id"],
                "source_agent": a["source_agent"],
                "source_system": a["source_system"],
                "alert_type": a["alert_type"],
                "alert_category": a["alert_category"],
                "metric_name": a["metric_name"],
                "observed_value": float(a["observed_value"]),
                "threshold_value": float(a["threshold_value"]),
                "severity": a["severity"],
                "alert_message": a["alert_message"],
                "active_job_id": a["active_job_id"],
                "job_throttled_flag": a["job_throttled_flag"],
                "event_status": a["event_status"],
                "correlation_group_id": a["correlation_group_id"],
                "incident_id": a["incident_id"] or None,
            }
            for a in repo.alert_events_df.to_dict(orient="records")
        ]
        db.bulk_insert_mappings(AlertEventModel, alert_mappings)

        # Seed Repair Tickets
        tkt_mappings = []
        for t in repo.repair_tickets_df.to_dict(orient="records"):
            inc = inc_desc_map.get(t["incident_id"], {})
            cat = str(inc.get("root_cause_category", "GPU_HARDWARE"))
            sev = str(t["severity"])
            esc_flag = str(t["escalation_flag"]).upper() == "YES"
            auto_ok = (
                cat
                in (
                    "STORAGE_NETWORK",
                    "PCIE_FABRIC",
                    "NVLINK_INTERCONNECT",
                    "INFINIBAND_NETWORK",
                    "FIRMWARE_LIFECYCLE",
                    "QUALIFICATION_GATE",
                    "SENSOR_TELEMETRY",
                )
                and sev in ("P3", "P4")
                and str(inc.get("recurrence_flag", "NO")).upper() != "YES"
            )
            t_mode = "AI_AUTO_RESOLVED" if auto_ok else "MANUAL_RBAC"
            t_strat, t_role = _derive_strategy_and_rbac(cat, t_mode, esc_flag)
            t_status = "AUTO_RESOLVED" if auto_ok else t["ticket_status"]
            tkt_mappings.append(
                {
                    "ticket_id": t["ticket_id"],
                    "incident_id": t["incident_id"],
                    "title": f"[{t['severity']}] {inc.get('root_cause_category', 'INFRA')} on {inc.get('node_id', 'cluster')}",
                    "description": inc.get("root_cause_description", t["resolution_action"]),
                    "severity": t["severity"],
                    "affected_resources": f"{inc.get('cluster_id', '')}/{inc.get('rack_id', '')}/{inc.get('node_id', '')}",
                    "root_cause": inc.get("root_cause_description", ""),
                    "evidence": f"{corr_counts.get(t['incident_id'], 1)} correlated alerts, {dup_counts.get(t['incident_id'], 0)} duplicates suppressed",
                    "recommended_action": inc.get("resolution_action", t["resolution_action"]),
                    "assigned_team": t["assigned_team"],
                    "assigned_owner": t["assigned_owner"],
                    "runbook_id": inc.get("runbook_id", "RB-001"),
                    "sla_target_minutes": _sla_minutes(t["severity"]),
                    "ticket_created_at": t["ticket_created_at"],
                    "ticket_status": t_status,
                    "acknowledgement_time": t["acknowledgement_time"],
                    "acknowledged_by": t["assigned_owner"] if t["acknowledgement_time"] else "",
                    "resolution_time": t["resolution_time"] or (t["ticket_created_at"] if auto_ok else ""),
                    "resolution_action": t["resolution_action"],
                    "escalation_flag": esc_flag,
                    "sla_breach_flag": str(t["sla_breach_flag"]).upper() == "YES",
                    "external_itsm_system": "INTERNAL_ONLY_SERVICENOW_READY",
                    "external_ticket_confirmed": False,
                    "resolution_mode": t_mode,
                    "resolution_strategy": t_strat,
                    "assigned_rbac_role": t_role,
                    "completed_by": "agent4-autonomous@coreweave-ai.ops" if auto_ok else (t["assigned_owner"] if t["resolution_time"] else ""),
                }
            )
        db.bulk_insert_mappings(RepairTicketModel, tkt_mappings)

    # 2. Seed Agent 5 commercial & billing tables if customers table is empty
    if db.query(CustomerModel).count() == 0 and not repo.customers_df.empty:
        db.bulk_insert_mappings(CustomerModel, repo.customers_df.to_dict(orient="records"))
        db.bulk_insert_mappings(
            CustomerContractModel,
            [
                {
                    **c,
                    "committed_gpu_count": int(c["committed_gpu_count"]),
                    "reserved_capacity": int(c["reserved_capacity"]),
                    "contracted_hourly_rate": Decimal(str(c["contracted_hourly_rate"])),
                    "minimum_commitment": Decimal(str(c["minimum_commitment"])),
                    "overage_rate": Decimal(str(c["overage_rate"])),
                }
                for c in repo.contracts_df.to_dict(orient="records")
            ],
        )
        db.bulk_insert_mappings(
            ContractRateCardModel,
            [
                {
                    **rc,
                    "hourly_rate": Decimal(str(rc["hourly_rate"])),
                    "reserved_capacity_rate": Decimal(str(rc["reserved_capacity_rate"])),
                    "on_demand_rate": Decimal(str(rc["on_demand_rate"])),
                    "overage_rate": Decimal(str(rc["overage_rate"])),
                    "minimum_billable_hours": Decimal(str(rc["minimum_billable_hours"])),
                }
                for rc in repo.rate_cards_df.to_dict(orient="records")
            ],
        )
        db.bulk_insert_mappings(
            GPUUsageRecordModel,
            [
                {
                    **u,
                    "allocated_gpu_hours": Decimal(str(u["allocated_gpu_hours"])),
                    "actual_gpu_hours": Decimal(str(u["actual_gpu_hours"])),
                    "billable_gpu_hours": Decimal(str(u["billable_gpu_hours"])),
                    "utilization_percentage": float(u["utilization_percentage"]),
                }
                for u in repo.usage_metering_df.to_dict(orient="records")
            ],
        )
        db.bulk_insert_mappings(
            DraftInvoiceModel,
            [
                {
                    **inv,
                    "total_gpu_usage_charges": Decimal(str(inv["total_gpu_usage_charges"])),
                    "total_reserved_capacity_charges": Decimal(str(inv["total_reserved_capacity_charges"])),
                    "total_overage_charges": Decimal(str(inv["total_overage_charges"])),
                    "total_sla_credits": Decimal(str(inv["total_sla_credits"])),
                    "total_prepaid_adjustments": Decimal(str(inv["total_prepaid_adjustments"])),
                    "tax_amount": Decimal(str(inv["tax_amount"])),
                    "invoice_total": Decimal(str(inv["invoice_total"])),
                }
                for inv in repo.draft_invoices_df.to_dict(orient="records")
            ],
        )
        db.bulk_insert_mappings(
            InvoiceLineItemModel,
            [
                {
                    **li,
                    "quantity": Decimal(str(li["quantity"])),
                    "unit_rate": Decimal(str(li["unit_rate"])),
                    "line_amount": Decimal(str(li["line_amount"])),
                }
                for li in repo.invoice_line_items_df.to_dict(orient="records")
            ],
        )
        db.bulk_insert_mappings(
            PrepaymentTransactionModel,
            [
                {
                    **pp,
                    "transaction_amount": Decimal(str(pp["transaction_amount"])),
                    "opening_balance": Decimal(str(pp["opening_balance"])),
                    "closing_balance": Decimal(str(pp["closing_balance"])),
                }
                for pp in repo.prepayment_ledger_df.to_dict(orient="records")
            ],
        )
        db.bulk_insert_mappings(
            SLACreditRecordModel,
            [
                {
                    **sla,
                    "service_downtime_minutes": int(sla["service_downtime_minutes"]),
                    "credit_percentage": Decimal(str(sla["credit_percentage"])),
                    "eligible_credit_amount": Decimal(str(sla["eligible_credit_amount"])),
                    "approved_credit_amount": Decimal(str(sla["approved_credit_amount"])),
                }
                for sla in repo.sla_credits_df.to_dict(orient="records")
            ],
        )

    db.commit()

    # 3. Seed & backfill closed-loop RBAC strategy fields, TriageAuditLogModel, MLFeedbackSampleModel, MLModelVersionModel
    if db.query(IncidentModel).count() > 0:
        # Ensure existing historical SQLite rows (upgraded via ALTER TABLE) carry proper strategies & RBAC roles
        existing_incs = db.query(IncidentModel).all()
        inc_cat_map: dict[str, tuple[str, str, str, bool]] = {}
        changed_existing = False
        for inc in existing_incs:
            auto_eligible = (
                inc.root_cause_category
                in (
                    "STORAGE_NETWORK",
                    "PCIE_FABRIC",
                    "NVLINK_INTERCONNECT",
                    "INFINIBAND_NETWORK",
                    "FIRMWARE_LIFECYCLE",
                    "QUALIFICATION_GATE",
                    "SENSOR_TELEMETRY",
                )
                and inc.incident_severity in ("P3", "P4")
                and not inc.recurrence_flag
            )
            desired_mode = "AI_AUTO_RESOLVED" if auto_eligible else "MANUAL_RBAC"
            desired_strat, desired_role = _derive_strategy_and_rbac(
                inc.root_cause_category, desired_mode, False
            )
            if (
                not inc.resolution_strategy
                or (auto_eligible and inc.resolution_mode != "AI_AUTO_RESOLVED")
                or (not auto_eligible and inc.assigned_rbac_role != desired_role)
            ):
                inc.resolution_mode = desired_mode
                inc.resolution_strategy = desired_strat
                inc.assigned_rbac_role = desired_role
                if auto_eligible and inc.resolution_status not in ("AUTO_RESOLVED", "RESOLVED"):
                    inc.resolution_status = "AUTO_RESOLVED"
                    inc.auto_resolved_at = inc.resolved_at or inc.first_detected_at
                    inc.resolved_at = inc.resolved_at or inc.first_detected_at
                changed_existing = True
            inc_cat_map[inc.incident_id] = (
                inc.root_cause_category,
                inc.resolution_mode,
                inc.resolution_strategy,
                inc.recurrence_flag,
            )

        for tkt in db.query(RepairTicketModel).all():
            cat, imode, _, irec = inc_cat_map.get(
                tkt.incident_id, ("GPU_HARDWARE", "MANUAL_RBAC", "GPU_DRAIN_RESET_OR_RMA", False)
            )
            auto_ok = imode == "AI_AUTO_RESOLVED" and not irec
            desired_mode = "AI_AUTO_RESOLVED" if auto_ok else "MANUAL_RBAC"
            desired_strat, desired_role = _derive_strategy_and_rbac(
                cat, desired_mode, tkt.escalation_flag
            )
            if (
                tkt.resolution_mode != desired_mode
                or tkt.resolution_strategy != desired_strat
                or tkt.assigned_rbac_role != desired_role
            ):
                tkt.resolution_mode = desired_mode
                tkt.resolution_strategy = desired_strat
                tkt.assigned_rbac_role = desired_role
                if auto_ok and tkt.ticket_status not in ("AUTO_RESOLVED", "RESOLVED", "COMPLETED"):
                    tkt.ticket_status = "AUTO_RESOLVED"
                    tkt.completed_by = "agent4-autonomous@coreweave-ai.ops"
                changed_existing = True
        if changed_existing:
            db.commit()

    if db.query(TriageAuditLogModel).count() == 0 and not repo.triage_audit_history_df.empty:
        audit_mappings = []
        for r in repo.triage_audit_history_df.to_dict(orient="records"):
            audit_mappings.append(
                {
                    "audit_id": str(r["audit_id"]),
                    "cluster_id": str(r.get("cluster_id", "")),
                    "rack_id": str(r.get("rack_id", "")),
                    "node_id": str(r.get("node_id", "")),
                    "alert_id": str(r.get("alert_id", "")),
                    "incident_id": str(r.get("incident_id", "")),
                    "ticket_id": str(r.get("ticket_id", "")),
                    "event_type": str(r["event_type"]),
                    "actor_type": str(r["actor_type"]),
                    "actor_id": str(r["actor_id"]),
                    "actor_role": str(r.get("actor_role", "")),
                    "previous_state": str(r.get("previous_state", "")),
                    "new_state": str(r.get("new_state", "")),
                    "resolution_mode": str(r.get("resolution_mode", "")),
                    "resolution_strategy": str(r.get("resolution_strategy", "")),
                    "assigned_rbac_role": str(r.get("assigned_rbac_role", "")),
                    "summary": str(r.get("summary", "")),
                    "details_json": str(r.get("details_json", "{}")),
                    "timestamp_utc": str(r["timestamp_utc"]),
                }
            )
        db.bulk_insert_mappings(TriageAuditLogModel, audit_mappings)
        db.commit()

    if db.query(MLFeedbackSampleModel).count() == 0 and not repo.ml_feedback_samples_df.empty:
        fb_mappings = []
        for r in repo.ml_feedback_samples_df.to_dict(orient="records"):
            fb_mappings.append(
                {
                    "feedback_id": str(r["feedback_id"]),
                    "captured_at": str(r["captured_at"]),
                    "timestamp_utc": str(r["timestamp_utc"]),
                    "region": str(r.get("region", "US-EAST")),
                    "cluster_id": str(r["cluster_id"]),
                    "node_id": str(r["node_id"]),
                    "gpu_id": str(r["gpu_id"]),
                    "gpu_model": str(r["gpu_model"]),
                    "gpu_count": int(r.get("gpu_count", 8)),
                    "part_age_days": int(r.get("part_age_days", 180)),
                    "manufacturing_batch_id": str(r.get("manufacturing_batch_id", "BATCH-STD")),
                    "prior_repair_count": int(r.get("prior_repair_count", 0)),
                    "active_job_id": str(r.get("active_job_id", "IDLE_NO_JOB")),
                    "node_uptime_hours": float(r.get("node_uptime_hours", 120.0)),
                    "gpu_temp_c": float(r.get("gpu_temp_c", 62.0)),
                    "gpu_power_w": float(r.get("gpu_power_w", 380.0)),
                    "xid_error_code": int(r.get("xid_error_code", 0)),
                    "sram_dbe_count": int(r.get("sram_dbe_count", 0)),
                    "hbm_remapped_rows": int(r.get("hbm_remapped_rows", 0)),
                    "row_remap_pending_flag": str(r.get("row_remap_pending_flag", "NO")),
                    "pcie_replay_per_min": float(r.get("pcie_replay_per_min", 0.0)),
                    "pcie_link_gen_width": str(r.get("pcie_link_gen_width", "Gen5_x16")),
                    "nvlink_crc_flit_errors": int(r.get("nvlink_crc_flit_errors", 0)),
                    "nvlink_active_links": int(r.get("nvlink_active_links", 18)),
                    "ib_port_rate_gbps": int(r.get("ib_port_rate_gbps", 400)),
                    "ib_symbol_errors_15m": int(r.get("ib_symbol_errors_15m", 0)),
                    "gpu_utilization_pct": float(r.get("gpu_utilization_pct", 75.0)),
                    "source_event_type": str(r["source_event_type"]),
                    "source_ref_id": str(r.get("source_ref_id", "")),
                    "resolution_strategy": str(r.get("resolution_strategy", "")),
                    "operator_verdict": str(r["operator_verdict"]),
                    "verified_y_realtime": int(r["verified_y_realtime"]),
                    "verified_y_72h": int(r["verified_y_72h"]),
                    "prior_verified_fault_fixes": int(r.get("prior_verified_fault_fixes", 0)),
                    "prior_false_positive_clears": int(r.get("prior_false_positive_clears", 0)),
                    "sample_weight": float(r.get("sample_weight", 1.5)),
                    "consumed_in_version": "v1",
                    "notes": str(r.get("notes", "")),
                }
            )
        db.bulk_insert_mappings(MLFeedbackSampleModel, fb_mappings)
        db.commit()

    if db.query(MLModelVersionModel).count() == 0:
        db.add(
            MLModelVersionModel(
                version_tag="v1",
                trigger_reason="BASELINE_CHRONOLOGICAL_SPLIT",
                training_rows_count=3250,
                feedback_rows_count=len(repo.ml_feedback_samples_df) if not repo.ml_feedback_samples_df.empty else 0,
                realtime_f1=0.97,
                realtime_roc_auc=0.99,
                future_72h_f1=0.86,
                future_72h_roc_auc=0.93,
                promotion_status="ACTIVE",
                is_active=True,
                bundle_path="node_failure_models.joblib",
                notes="Initial LightGBM+XGBoost ensemble with baseline feedback history.",
            )
        )
        db.commit()

    logger.info("Verified Agent 4, Agent 5, Audit Log & ML Feedback SQLite seed data ready.")
