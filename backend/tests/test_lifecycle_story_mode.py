"""Tests for End-to-End Incident & Restoration Lifecycle Story Mode & 4-Benchmark Suite."""

from __future__ import annotations

from backend.core.database import QuarantineRecordModel, SessionLocal
from backend.core.lifecycle import evaluate_benchmark_suite
from backend.core.models_hitl import AssetRuntimeStateModel, HITLActionModel
from backend.core.models_triage_billing import RepairTicketModel, TriageAuditLogModel


def test_deterministic_benchmark_evaluation_rules():
    """All 4 benchmarks evaluate deterministically without any LLM involvement."""
    pass_suite = evaluate_benchmark_suite(
        {
            "sram_dbe_count": 0,
            "xid_error_code": 0,
            "nccl_bandwidth_pct": 94.5,
            "ib_port_rate_gbps": 400,
            "gpu_junction_temp_c": 78.2,
            "clock_throttling_pct": 0.0,
            "pcie_replay_spikes": 0,
            "node_scheduler_status": "Ready",
        }
    )
    assert len(pass_suite) == 4
    assert all(b["passed"] is True and b["status"] == "PASS" for b in pass_suite)

    # Boundary violations must deterministically fail the exact test
    fail_suite = evaluate_benchmark_suite(
        {
            "sram_dbe_count": 1,
            "xid_error_code": 79,
            "nccl_bandwidth_pct": 89.0,
            "ib_port_rate_gbps": 400,
            "gpu_junction_temp_c": 84.0,
            "clock_throttling_pct": 12.0,
            "pcie_replay_spikes": 2,
            "node_scheduler_status": "NotReady",
        }
    )
    assert all(b["passed"] is False and b["status"] == "FAIL" for b in fail_suite)


def test_story_mode_auto_recovery_resolves_emerald_green_and_unlocks(app_client):
    r_auth = app_client.post("/api/auth/demo")
    assert r_auth.status_code == 200
    headers = {"Authorization": f"Bearer {r_auth.json()['access_token']}"}

    r_trig = app_client.post(
        "/api/lifecycle/trigger",
        json={
            "entity_id": "cw-node-014",
            "scenario": "auto_recovery",
            "step_delay_sec": 0.0,
        },
        headers=headers,
    )
    assert r_trig.status_code == 200
    body = r_trig.json()
    assert body["stage"] == "RESOLVED"
    assert body["lock_active"] is False
    assert body["just_restored"] is True
    assert body["benchmarks_passed_count"] == 4
    assert all(b["status"] == "PASS" for b in body["benchmark_results_json"])
    assert body["estimated_revenue_protected_usd"] > 0
    assert body["gpu_hours_saved"] > 0

    # Verify heatmap sync in /api/dashboard/overview shows Emerald Green & unlocked
    r_ov = app_client.get("/api/dashboard/overview", headers=headers)
    assert r_ov.status_code == 200
    n014 = next(n for n in r_ov.json()["node_heatmap"] if n["node_id"] == "cw-node-014")
    assert n014["tile_hex"] == "#2EC48B"
    assert n014["hitl_lock_state"] == "NONE"
    assert n014["lifecycle_stage"] == "RESOLVED"
    assert n014["lifecycle_just_restored"] is True

    # Verify audit trail entries recorded
    with SessionLocal() as db:
        rt = db.get(AssetRuntimeStateModel, "cw-node-014")
        assert rt is not None and rt.lock_state == "NONE"
        auds = (
            db.query(TriageAuditLogModel)
            .filter(TriageAuditLogModel.node_id == "cw-node-014")
            .all()
        )
        ev_types = {a.event_type for a in auds}
        assert "LIFECYCLE_ALERT_RAISED" in ev_types
        assert "LIFECYCLE_REMEDIATING" in ev_types
        assert "LIFECYCLE_BENCHMARK_TESTING" in ev_types
        assert "LIFECYCLE_RESOLVED" in ev_types


def test_story_mode_persistent_fault_locks_escalates_and_human_override_clears(app_client):
    r_auth = app_client.post("/api/auth/demo")
    headers = {"Authorization": f"Bearer {r_auth.json()['access_token']}"}

    r_trig = app_client.post(
        "/api/lifecycle/trigger",
        json={
            "entity_id": "cw-node-008",
            "scenario": "persistent_fault",
            "step_delay_sec": 0.0,
        },
        headers=headers,
    )
    assert r_trig.status_code == 200
    body = r_trig.json()
    assert body["stage"] == "MANUAL_INTERVENTION_NEEDED"
    assert body["lock_active"] is True
    assert body["escalation_ticket_id"].startswith("TKT-LC-")
    assert body["hitl_action_id"].startswith("HITL-")
    bm1 = next(b for b in body["benchmark_results_json"] if b["test_id"] == "BM-01")
    assert bm1["status"] == "FAIL" and bm1["passed"] is False

    # Verify heatmap sync stays Coral Red & locked awaiting manual RMA
    r_ov = app_client.get("/api/dashboard/overview", headers=headers)
    assert r_ov.status_code == 200
    n008 = next(n for n in r_ov.json()["node_heatmap"] if n["node_id"] == "cw-node-008")
    assert n008["tile_hex"] == "#F9576E"
    assert n008["hitl_lock_state"] == "MANUAL_INTERVENTION_NEEDED"
    assert n008["lifecycle_stage"] == "MANUAL_INTERVENTION_NEEDED"

    # Verify hard quarantine, escalated ticket, and pending HITL action exist
    with SessionLocal() as db:
        q = db.get(QuarantineRecordModel, "cw-node-008")
        assert q is not None and q.status == "QUARANTINED"
        tkt = db.get(RepairTicketModel, body["escalation_ticket_id"])
        assert tkt is not None and tkt.escalation_flag is True
        hitl = db.get(HITLActionModel, body["hitl_action_id"])
        assert hitl is not None and hitl.status == "PENDING"

    # Acknowledge from Story Drawer first
    r_ack = app_client.post(
        "/api/lifecycle/cw-node-008/resolve-hitl",
        json={"action": "ACKNOWLEDGE", "notes": "Technician checking HBM logs"},
        headers=headers,
    )
    assert r_ack.status_code == 200
    assert "Acknowledged" in r_ack.json()["human_decision"]

    # Override & Clear -> transitions tile to Emerald Green RESOLVED and unlocks
    r_ovr = app_client.post(
        "/api/lifecycle/cw-node-008/resolve-hitl",
        json={"action": "OVERRIDE_CLEAR", "notes": "False ECC counter alarm verified"},
        headers=headers,
    )
    assert r_ovr.status_code == 200
    assert r_ovr.json()["stage"] == "RESOLVED"
    assert r_ovr.json()["lock_active"] is False

    r_ov2 = app_client.get("/api/dashboard/overview", headers=headers)
    n008_after = next(n for n in r_ov2.json()["node_heatmap"] if n["node_id"] == "cw-node-008")
    assert n008_after["tile_hex"] == "#2EC48B"
    assert n008_after["hitl_lock_state"] == "NONE"


def test_agent4_cluster_node_targets_and_incident_remediate_verify(app_client):
    r_auth = app_client.post("/api/auth/demo")
    assert r_auth.status_code == 200
    headers = {"Authorization": f"Bearer {r_auth.json()['access_token']}"}

    # 1. Verify topology targets endpoint lists clusters and nodes
    r_topo = app_client.get("/api/alert-triage/topology-targets", headers=headers)
    assert r_topo.status_code == 200
    topo = r_topo.json()
    assert len(topo["clusters"]) >= 1
    assert len(topo["nodes"]) == 50
    target = next(n for n in topo["nodes"] if n["node_id"] == "cw-node-011")

    # 2. Inject cluster/node-targeted auto_recovery event via Agent 4
    r_drill = app_client.post(
        "/api/alert-triage/simulate-node-event",
        json={
            "cluster_id": target["cluster_id"],
            "node_id": target["node_id"],
            "scenario": "auto_recovery",
            "step_delay_sec": 0.0,
        },
        headers=headers,
    )
    assert r_drill.status_code == 200
    assert r_drill.json()["stage"] == "RESOLVED"
    assert r_drill.json()["benchmarks_passed_count"] == 4

    # 3. Inject cluster/node-targeted persistent_fault and verify real Incident/Ticket escalation
    r_fault = app_client.post(
        "/api/alert-triage/simulate-node-event",
        json={
            "cluster_id": target["cluster_id"],
            "node_id": "cw-node-012",
            "scenario": "persistent_fault",
            "step_delay_sec": 0.0,
        },
        headers=headers,
    )
    assert r_fault.status_code == 200
    fault_body = r_fault.json()
    assert fault_body["stage"] == "MANUAL_INTERVENTION_NEEDED"
    assert fault_body["lock_active"] is True
    assert fault_body["escalation_ticket_id"]

    # 4. Run remediate-verify directly on an open Agent 4 Incident
    r_ov = app_client.get("/api/alert-triage/overview", headers=headers)
    assert r_ov.status_code == 200
    open_inc = next(
        (i for i in r_ov.json()["active_incidents"] if i["node_id"] == "cw-node-012" and i["resolution_status"] == "OPEN"),
        None,
    )
    assert open_inc is not None
    r_rem = app_client.post(
        f"/api/alert-triage/incidents/{open_inc['incident_id']}/remediate-verify",
        json={"step_delay_sec": 0.0},
        headers=headers,
    )
    assert r_rem.status_code == 200
    assert r_rem.json()["entity_id"] == "cw-node-012"
