"""Tests for deterministic risk/revenue calculators, HITL approval state machine, and synthesis APIs."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.agents.power_thermal import classify_power_thermal_row, compute_rack_baseline
from backend.core.database import Base, QuarantineRecordModel
from backend.core.datasets import get_dataset_repo
from backend.core.hitl import decide_hitl_action, execute_hitl_action, propose_hitl_action
from backend.core.models_hitl import AssetRuntimeStateModel
from backend.core.models_triage_billing import IncidentModel
from backend.core.revenue import (
    COLOR_CRITICAL,
    COLOR_HEALTHY,
    COLOR_HIGH_WARNING,
    COLOR_WARNING,
    classify_risk_tier,
    compute_incident_revenue_metrics,
    compute_node_failure_metrics,
)


def _memory_session():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    return sessionmaker(bind=eng)()


def test_semantic_color_tiers():
    assert classify_risk_tier(10.0) == ("HEALTHY", COLOR_HEALTHY)
    assert classify_risk_tier(32.0) == ("WARNING", COLOR_WARNING)
    assert classify_risk_tier(61.0) == ("HIGH_WARNING", COLOR_HIGH_WARNING)
    assert classify_risk_tier(88.0) == ("CRITICAL", COLOR_CRITICAL)
    assert classify_risk_tier(12.0, is_critical_override=True) == ("CRITICAL", COLOR_CRITICAL)


def test_deterministic_node_and_cooling_revenue_math():
    repo = get_dataset_repo()
    healthy_row = {
        "node_id": "cw-node-001",
        "gpu_model": "H100_SXM5_80GB",
        "active_job_id": "job-0001",
        "xid_error_code": 0,
        "hbm_remapped_rows": 4,
        "sram_dbe_count": 0,
        "pcie_replay_per_min": 0.2,
        "nvlink_crc_flit_errors": 0,
        "nvlink_active_links": 18,
        "ib_port_rate_gbps": 400,
        "ib_symbol_errors_15m": 0,
        "gpu_temp_c": 64.0,
        "gpu_power_w": 430.0,
        "hbm_remap_vel_24h": 0.0,
    }
    m_ok = compute_node_failure_metrics(
        row=healthy_row,
        rt_prob=0.04,
        f72_prob=0.08,
        guardrail_triggered=False,
        repo=repo,
    )
    assert m_ok["node_failure_risk_score"] < 25.0
    assert m_ok["tile_hex"] == COLOR_HEALTHY
    assert m_ok["nvlink_fabric_health_pct"] >= 95.0

    critical_row = {
        **healthy_row,
        "xid_error_code": 79,
        "hbm_remapped_rows": 495,
        "pcie_replay_per_min": 14.5,
        "nvlink_crc_flit_errors": 140,
        "ib_port_rate_gbps": 200,
        "gpu_temp_c": 88.0,
    }
    m_crit = compute_node_failure_metrics(
        row=critical_row,
        rt_prob=0.95,
        f72_prob=0.98,
        guardrail_triggered=True,
        repo=repo,
    )
    assert m_crit["node_failure_risk_score"] >= 90.0
    assert m_crit["tile_hex"] == COLOR_CRITICAL
    assert m_crit["estimated_revenue_at_risk_usd"] > 0.0
    assert m_crit["gpu_hours_at_risk"] > 0.0

    df = repo.power_thermal_df
    b = compute_rack_baseline(df, "rack-01", "H100_SXM5_80GB", "Air_InRow")
    sensor_row = df[df["scenario_type"] == "Sensor_Fault_False_Spike"].iloc[0].to_dict()
    ev_sensor = classify_power_thermal_row(sensor_row, b, repo=repo)
    assert ev_sensor.is_sensor_fault is True
    assert ev_sensor.throttling_risk_score < 50.0
    assert ev_sensor.tile_hex == COLOR_WARNING

    emerg_row = df[df["scenario_type"] == "Manifold_Leak_Sudden_Pressure_Drop"].iloc[0].to_dict()
    ev_emerg = classify_power_thermal_row(emerg_row, b, repo=repo)
    assert ev_emerg.is_real_thermal_emergency is True
    assert ev_emerg.throttling_risk_score >= 80.0
    assert ev_emerg.tile_hex == COLOR_CRITICAL
    assert ev_emerg.estimated_revenue_protected_usd > 0.0


def test_hitl_state_machine_and_incident_burn():
    repo = get_dataset_repo()
    with _memory_session() as db:
        # 1. Node Cordon & Drain HITL roundtrip
        act = propose_hitl_action(
            db,
            tick_id=1,
            agent_name="node_failure_watchdog",
            entity_type="node",
            entity_id="cw-node-005",
            cluster_id="cw-cls-01",
            action_type="CORDON_AND_DRAIN",
            severity="CRITICAL",
            proposed_payload={"node_id": "cw-node-005", "gpu_model": "H100_SXM5_80GB"},
            estimated_revenue_protected_usd=185.5,
            gpu_hours_saved=24.0,
            goodput_preserved_pct=94.0,
            rationale_summary="Xid 79 fault detected",
        )
        assert act is not None and act.status == "PENDING"

        # Idempotent call does not duplicate PENDING action
        act2 = propose_hitl_action(
            db,
            tick_id=2,
            agent_name="node_failure_watchdog",
            entity_type="node",
            entity_id="cw-node-005",
            cluster_id="cw-cls-01",
            action_type="CORDON_AND_DRAIN",
            severity="CRITICAL",
            proposed_payload={"node_id": "cw-node-005", "gpu_model": "H100_SXM5_80GB"},
            estimated_revenue_protected_usd=190.0,
            gpu_hours_saved=24.0,
            goodput_preserved_pct=94.0,
            rationale_summary="Xid 79 fault detected",
        )
        assert act2 is not None and act2.action_id == act.action_id

        rt = db.get(AssetRuntimeStateModel, "cw-node-005")
        assert rt is not None and rt.lock_state == "PENDING_HITL"

        # Two-step APPROVED -> EXECUTED
        approved = decide_hitl_action(
            db,
            action_id=act.action_id,
            decision="APPROVED",
            actor_email="admin@coreweave-ai.ops",
            actor_role="admin",
            execute_immediately=False,
        )
        assert approved.status == "APPROVED"

        executed = execute_hitl_action(
            db,
            action_id=act.action_id,
            actor_email="admin@coreweave-ai.ops",
            actor_role="admin",
        )
        assert executed.status == "EXECUTED"
        assert db.get(AssetRuntimeStateModel, "cw-node-005").lock_state == "CORDONED_DRAINED"
        assert db.get(QuarantineRecordModel, "cw-node-005").status == "QUARANTINED"

        # 2. Rejection unlocks PENDING_HITL
        act_rack = propose_hitl_action(
            db,
            tick_id=3,
            agent_name="power_thermal_guardian",
            entity_type="rack",
            entity_id="rack-07",
            cluster_id="cw-cls-02",
            action_type="COOLING_SETPOINT_OVERRIDE",
            severity="WARNING",
            proposed_payload={"rack_id": "rack-07", "pump_speed_delta_pct": 20.0, "inlet_temp_trim_c": -2.0},
            estimated_revenue_protected_usd=95.0,
            gpu_hours_saved=12.0,
            goodput_preserved_pct=14.0,
            rationale_summary="High inlet temperature",
        )
        assert act_rack is not None
        rejected = decide_hitl_action(
            db,
            action_id=act_rack.action_id,
            decision="REJECTED",
            actor_email="operator@coreweave-ai.ops",
            actor_role="operator",
            notes="False alarm",
        )
        assert rejected.status == "REJECTED"
        assert db.get(AssetRuntimeStateModel, "rack-07").lock_state == "NONE"

        # 3. Incident burn rate halts upon failover containment
        inc = IncidentModel(
            incident_id="INC-99901",
            idempotency_key="test-99901",
            cluster_id="cw-cls-01",
            rack_id="rack-02",
            node_id="cw-node-002",
            root_cause_category="THERMAL_COOLING",
            root_cause_description="CDU drop",
            confidence_score=0.92,
            first_detected_at="2026-10-05 10:00:00",
            incident_severity="P1",
            affected_gpu_count=16,
            affected_node_count=2,
            affected_job_count=1,
            customer_impact="JOB_THROTTLED",
            downtime_minutes=10,
            resolution_status="OPEN",
            resolution_action="Failover traffic",
            assigned_team="Facilities",
            assigned_owner="On-Call",
            runbook_id="RB-001",
        )
        db.add(inc)
        db.commit()

        burn_open = compute_incident_revenue_metrics(
            node_id="cw-node-002",
            rack_id="rack-02",
            root_cause_category="THERMAL_COOLING",
            incident_severity="P1",
            affected_gpu_count=16,
            affected_node_count=2,
            resolution_status="OPEN",
            downtime_minutes=10,
            repo=repo,
            is_contained=False,
        )
        assert burn_open["blast_radius_scope"] == "CDU_POD"
        assert burn_open["revenue_burn_usd_per_min"] > 0.0

        burn_contained = compute_incident_revenue_metrics(
            node_id="cw-node-002",
            rack_id="rack-02",
            root_cause_category="THERMAL_COOLING",
            incident_severity="P1",
            affected_gpu_count=16,
            affected_node_count=2,
            resolution_status="OPEN",
            downtime_minutes=10,
            repo=repo,
            is_contained=True,
        )
        assert burn_contained["revenue_burn_usd_per_min"] == 0.0
        assert burn_contained["tile_hex"] == COLOR_HEALTHY


def test_hitl_and_synthesis_api_endpoints(app_client):
    r_in = app_client.post(
        "/api/auth/signin",
        json={"email": "demo@coreweave-ai.ops", "password": "DemoOperator!2026"},
    )
    assert r_in.status_code == 200
    headers = {"Authorization": f"Bearer {r_in.json()['access_token']}"}

    # Verify enriched dashboard overview & heatmaps
    ov = app_client.get("/api/dashboard/overview", headers=headers)
    assert ov.status_code == 200
    body = ov.json()
    assert len(body["node_heatmap"]) == 50
    assert len(body["rack_heatmap"]) == 25
    assert len(body["incident_heatmap"]) == 25
    assert len(body["incident_node_heatmap"]) == 50
    assert "total_revenue_at_risk_usd" in body["kpi_summary"]
    assert "total_revenue_protected_usd" in body["kpi_summary"]
    assert "live_revenue_burn_usd_per_min" in body["kpi_summary"]

    # Step engine to guarantee HITL proposals exist
    app_client.post("/api/engine/control", json={"action": "step_once"}, headers=headers)

    hitl = app_client.get("/api/hitl/actions", headers=headers)
    assert hitl.status_code == 200
    hitl_body = hitl.json()
    assert "actions" in hitl_body

    # Test on-demand diagnosis, cooling synthesis & incident brief endpoints
    diag = app_client.post("/api/agents/node-failure/cw-node-001/diagnose", headers=headers)
    assert diag.status_code == 200
    assert diag.json()["node_id"] == "cw-node-001"
    assert len(diag.json()["plain_diagnosis"]) > 10

    synth = app_client.post("/api/agents/power-thermal/rack-01/synthesize", headers=headers)
    assert synth.status_code == 200
    assert synth.json()["rack_id"] == "rack-01"
    assert len(synth.json()["operational_tradeoff"]) > 10

    incs = app_client.get("/api/alert-triage/incidents?limit=5", headers=headers)
    assert incs.status_code == 200
    if incs.json():
        inc_id = incs.json()[0]["incident_id"]
        brief = app_client.post(f"/api/alert-triage/incidents/{inc_id}/brief", headers=headers)
        assert brief.status_code == 200
        b = brief.json()
        assert b["incident_id"] == inc_id
        assert len(b["diagnostic_checks"]) >= 2
        assert len(b["remediation_runbook"]) >= 2

    # Execute a pending HITL action if present and verify immediate tile lock update
    pending = [a for a in hitl_body["actions"] if a["status"] == "PENDING"]
    if pending:
        target = pending[0]
        # Viewer cannot approve HITL actions
        v_up = app_client.post(
            "/api/auth/signup",
            json={
                "email": "hitl_viewer@coreweave-test.io",
                "full_name": "HITL Viewer",
                "password": "StrongPassword!99",
                "role": "viewer",
            },
        )
        if v_up.status_code == 201:
            v_headers = {"Authorization": f"Bearer {v_up.json()['access_token']}"}
            forbid = app_client.post(
                f"/api/hitl/actions/{target['action_id']}/decide",
                json={"decision": "APPROVED", "execute_immediately": True},
                headers=v_headers,
            )
            assert forbid.status_code == 403

        dec = app_client.post(
            f"/api/hitl/actions/{target['action_id']}/decide",
            json={"decision": "APPROVED", "execute_immediately": True, "notes": "Approved in API test"},
            headers=headers,
        )
        assert dec.status_code == 200
        assert dec.json()["status"] == "EXECUTED"
