"""Tests for Closed-Loop AI Triage, 2-Role RBAC Queues, Audit Logs, and Self-Learning ML."""

from __future__ import annotations

from backend.agents.alert_triage import compute_alert_triage_kpis, run_alert_triage_cycle
from backend.core.database import SessionLocal
from backend.core.models_ml_feedback import MLFeedbackSampleModel, MLModelVersionModel
from backend.core.models_triage_billing import RepairTicketModel, TriageAuditLogModel
from backend.ml.self_learning import record_fix_feedback, rollback_model_version, run_self_learning_retrain


def test_closed_loop_auto_resolve_and_2role_rbac_routing(app_client):
    with SessionLocal() as db:
        before_kpis = compute_alert_triage_kpis(db)

        batch = [
            # 1. Transient spike -> AI_AUTO_RESOLVED + FALSE_POSITIVE_TRANSIENT ML feedback
            {
                "event_id": "CL-TRANS-1",
                "timestamp": "2026-10-27 09:00:00",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "cdu_id": "cdu-01",
                "node_id": "cw-node-003",
                "gpu_id": "cw-node-003-gpu-1",
                "alert_type": "PCIE_REPLAY_STORM",
                "alert_category": "PCIE_FABRIC",
                "metric_name": "pcie_replay_per_min",
                "observed_value": 1.1,
                "threshold_value": 8.0,
                "severity": "P4",
                "event_status": "TRANSIENT_CLEARED",
            },
            # 2. Non-recurring P3 storage alert -> AI_AUTO_RESOLVED via STORAGE_LINK_REROUTE_AUTO_VERIFY
            {
                "event_id": "CL-STOR-1",
                "timestamp": "2026-10-27 09:01:00",
                "cluster_id": "cw-cls-03",
                "rack_id": "rack-09",
                "cdu_id": "cdu-03",
                "node_id": "cw-node-029",
                "gpu_id": "cw-node-029-gpu-0",
                "alert_type": "NVME_RDMA_LATENCY_SPIKE",
                "alert_category": "STORAGE_NETWORK",
                "metric_name": "nvme_p99_latency_ms",
                "observed_value": 14.2,
                "threshold_value": 12.0,
                "severity": "P3",
            },
            # 3. Critical GPU XID -> MANUAL_RBAC routed to compute_sre
            {
                "event_id": "CL-GPU-1",
                "timestamp": "2026-10-27 09:02:00",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-02",
                "cdu_id": "cdu-01",
                "node_id": "cw-node-012",
                "gpu_id": "cw-node-012-gpu-2",
                "alert_type": "XID_CRITICAL_ERROR",
                "alert_category": "GPU_HARDWARE",
                "metric_name": "xid_error_code",
                "observed_value": 79.0,
                "threshold_value": 1.0,
                "severity": "P1",
            },
            # 4. Critical Thermal CDU -> MANUAL_RBAC routed to facilities_ops
            {
                "event_id": "CL-COOL-1",
                "timestamp": "2026-10-27 09:03:00",
                "cluster_id": "cw-cls-02",
                "rack_id": "rack-06",
                "cdu_id": "cdu-02",
                "node_id": "cw-node-018",
                "gpu_id": "cw-node-018-gpu-0",
                "alert_type": "CDU_COOLANT_FLOW_DROP",
                "alert_category": "THERMAL_COOLING",
                "metric_name": "cdu_flow_rate_lpm",
                "observed_value": 1.1,
                "threshold_value": 1.9,
                "severity": "P1",
            },
        ]

        res = run_alert_triage_cycle(
            tick_id=1201,
            sim_timestamp_utc="2026-10-27 09:03:30",
            raw_alerts=batch,
            db=db,
        )
        db.commit()

        assert res["auto_resolved"] >= 2
        after_kpis = compute_alert_triage_kpis(db)
        assert after_kpis.ai_auto_resolved_tickets >= before_kpis.ai_auto_resolved_tickets + 2
        assert after_kpis.ai_auto_resolution_rate_pct > 0.0

        gpu_tkt = (
            db.query(RepairTicketModel)
            .filter(RepairTicketModel.affected_resources.contains("cw-node-012"))
            .order_by(RepairTicketModel.ticket_id.desc())
            .first()
        )
        cool_tkt = (
            db.query(RepairTicketModel)
            .filter(RepairTicketModel.affected_resources.contains("cw-node-018"))
            .order_by(RepairTicketModel.ticket_id.desc())
            .first()
        )
        assert gpu_tkt is not None and gpu_tkt.assigned_rbac_role == "compute_sre"
        assert cool_tkt is not None and cool_tkt.assigned_rbac_role == "facilities_ops"
        gpu_tkt_id = gpu_tkt.ticket_id
        cool_tkt_id = cool_tkt.ticket_id

        # Verify ML feedback recorded for transient cleared alert on cw-node-003
        fb_trans = (
            db.query(MLFeedbackSampleModel)
            .filter(
                MLFeedbackSampleModel.node_id == "cw-node-003",
                MLFeedbackSampleModel.source_event_type == "AI_AUTO_RESOLVED",
            )
            .first()
        )
        assert fb_trans is not None
        assert fb_trans.verified_y_realtime == 0

    # Sign in with dedicated 2-role RBAC demo accounts
    r_sre = app_client.post("/api/auth/demo-compute-sre")
    assert r_sre.status_code == 200
    sre_headers = {"Authorization": f"Bearer {r_sre.json()['access_token']}"}
    assert r_sre.json()["user"]["role"] == "compute_sre"

    r_fac = app_client.post("/api/auth/demo-facilities-ops")
    assert r_fac.status_code == 200
    fac_headers = {"Authorization": f"Bearer {r_fac.json()['access_token']}"}
    assert r_fac.json()["user"]["role"] == "facilities_ops"

    # RBAC isolation check: Compute SRE CANNOT touch Facilities Ops ticket (403 Forbidden)
    r_forbidden = app_client.post(
        f"/api/alert-triage/tickets/{cool_tkt_id}/acknowledge",
        json={"notes": "Cross-role attempt"},
        headers=sre_headers,
    )
    assert r_forbidden.status_code == 403

    # Facilities Ops CANNOT touch Compute SRE ticket (403 Forbidden)
    r_forbidden2 = app_client.post(
        f"/api/alert-triage/tickets/{gpu_tkt_id}/acknowledge",
        json={"notes": "Cross-role attempt"},
        headers=fac_headers,
    )
    assert r_forbidden2.status_code == 403

    # Compute SRE acknowledges & completes its own ticket -> feeds ML Feedback
    r_ack = app_client.post(
        f"/api/alert-triage/tickets/{gpu_tkt_id}/acknowledge",
        json={"notes": "Compute SRE draining workload cleanly"},
        headers=sre_headers,
    )
    assert r_ack.status_code == 200
    assert r_ack.json()["ticket_status"] == "IN_PROGRESS"

    r_comp = app_client.post(
        f"/api/alert-triage/tickets/{gpu_tkt_id}/complete",
        json={
            "resolution_action": "Replaced faulty GPU riser and passed dcgmi level 4",
            "operator_verdict": "CONFIRMED_FAULT",
            "notes": "Confirmed hardware failure",
        },
        headers=sre_headers,
    )
    assert r_comp.status_code == 200
    assert r_comp.json()["ticket_status"] == "COMPLETED"
    assert r_comp.json()["completed_by"] == "compute-sre@coreweave-ai.ops"

    # Facilities Ops acknowledges & escalates thermal ticket -> routes to admin
    r_fac_ack = app_client.post(
        f"/api/alert-triage/tickets/{cool_tkt_id}/acknowledge",
        json={"notes": "Inspecting CDU valve manifold"},
        headers=fac_headers,
    )
    assert r_fac_ack.status_code == 200

    r_esc = app_client.post(
        f"/api/alert-triage/tickets/{cool_tkt_id}/escalate",
        json={"reason": "CDU pump redundancy degraded; escalating to Shift Admin", "target_role": "admin"},
        headers=fac_headers,
    )
    assert r_esc.status_code == 200
    assert r_esc.json()["escalation_flag"] is True
    assert r_esc.json()["assigned_rbac_role"] == "admin"

    # Verify Audit Log endpoint filters accurately per node
    r_audit = app_client.get(
        "/api/alert-triage/audit?node_id=cw-node-012",
        headers=sre_headers,
    )
    assert r_audit.status_code == 200
    logs = r_audit.json()["triage_audit_logs"]
    event_types = {l["event_type"] for l in logs}
    assert "TICKET_ACKNOWLEDGED" in event_types
    assert "TICKET_COMPLETED" in event_types
    assert "ML_FEEDBACK_CAPTURED" in event_types


def test_self_learning_retrain_regression_guard_and_rollback(app_client, tmp_path):
    r_sre = app_client.post("/api/auth/demo-compute-sre")
    sre_headers = {"Authorization": f"Bearer {r_sre.json()['access_token']}"}

    r_status_before = app_client.get("/api/ml/status", headers=sre_headers)
    assert r_status_before.status_code == 200
    initial_total = r_status_before.json()["total_feedback_samples"]

    # Record verified fix feedback with causal prior counters strictly non-leaking
    with SessionLocal() as db:
        fb1 = record_fix_feedback(
            db,
            node_id="cw-node-007",
            source_event_type="MANUAL_TICKET_COMPLETED",
            source_ref_id="TEST-SL-001",
            resolution_strategy="GPU_DRAIN_RESET_OR_RMA",
            operator_verdict="CONFIRMED_FAULT",
            notes="Verified XID 79 during stress test",
        )
        fb2 = record_fix_feedback(
            db,
            node_id="cw-node-007",
            source_event_type="QUARANTINE_RELEASED",
            source_ref_id="TEST-SL-002",
            resolution_strategy="POST_REPAIR_VERIFICATION_CLEAR",
            operator_verdict="FALSE_POSITIVE_TRANSIENT",
            notes="Transient glitch cleared post reboot",
        )
        assert fb1 is not None and fb2 is not None
        assert fb2.prior_verified_fault_fixes >= fb1.prior_verified_fault_fixes + 1

        # Trigger synchronous replay-buffer retrain inside isolated tmp model directory
        retrain_res = run_self_learning_retrain(
            db_factory=SessionLocal,
            model_dir=tmp_path,
            trigger_reason="PYTEST_VERIFICATION",
            force=True,
        )
        assert retrain_res["status"] == "PROMOTED"
        assert retrain_res["realtime_f1"] >= 0.90
        assert retrain_res["future_72h_roc_auc"] >= 0.80
        promoted_ver = retrain_res["version_tag"]

        ver_row = (
            db.query(MLModelVersionModel)
            .filter(MLModelVersionModel.version_tag == promoted_ver)
            .first()
        )
        assert ver_row is not None and ver_row.is_active is True

        # Ensure audit log captured ML_MODEL_PROMOTED
        aud = (
            db.query(TriageAuditLogModel)
            .filter(
                TriageAuditLogModel.event_type == "ML_MODEL_PROMOTED",
                TriageAuditLogModel.new_state == promoted_ver,
            )
            .first()
        )
        assert aud is not None

        # Verify rollback to v1 works cleanly
        rolled = rollback_model_version(db, "v1", actor_email="admin@coreweave-ai.ops")
        assert rolled.version_tag == "v1"
        assert rolled.is_active is True

    r_status_after = app_client.get("/api/ml/status", headers=sre_headers)
    assert r_status_after.status_code == 200
    assert r_status_after.json()["total_feedback_samples"] >= initial_total + 2
