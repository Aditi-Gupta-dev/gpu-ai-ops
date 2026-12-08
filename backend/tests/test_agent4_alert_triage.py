"""Comprehensive unit & integration tests for Agent 4 (Alert Triage Agent) and datasets."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.agents.alert_triage import (
    AlertTriageConfig,
    correlate_alerts_into_groups,
    deduplicate_alerts,
    normalize_alert_event,
    run_alert_triage_cycle,
)
from backend.core.database import Base
from backend.core.datasets import get_dataset_repo
from backend.core.models_triage_billing import IncidentModel, RepairTicketModel
from backend.core.seed_triage_billing import seed_agent4_agent5_tables
from scripts.validate_agent_datasets import validate_all


def _fresh_session():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    import backend.core.models_triage_billing  # noqa: F401

    Base.metadata.create_all(bind=eng)
    SessionCls = sessionmaker(bind=eng)
    db = SessionCls()
    seed_agent4_agent5_tables(db, get_dataset_repo())
    return db


def test_generated_datasets_pass_all_integrity_checks():
    ok, checks = validate_all()
    failed = [c for c in checks if c["status"] != "PASS"]
    assert ok, f"Dataset checks failed: {failed}"


def test_agent4_deduplication_preserves_worsening_conditions():
    raw = [
        normalize_alert_event(
            {
                "event_id": "E-1",
                "timestamp": "2026-10-10 12:00:00",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "node_id": "cw-node-001",
                "gpu_id": "cw-node-001-gpu-0",
                "alert_type": "GPU_THERMAL_TLIMIT_BREACH",
                "alert_category": "THERMAL_COOLING",
                "metric_name": "hbm_memory_temp_c",
                "observed_value": 91.0,
                "threshold_value": 95.0,
                "severity": "P3",
            }
        ),
        # Identical bounce within 60s -> MUST suppress
        normalize_alert_event(
            {
                "event_id": "E-2",
                "timestamp": "2026-10-10 12:01:00",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "node_id": "cw-node-001",
                "gpu_id": "cw-node-001-gpu-0",
                "alert_type": "GPU_THERMAL_TLIMIT_BREACH",
                "alert_category": "THERMAL_COOLING",
                "metric_name": "hbm_memory_temp_c",
                "observed_value": 91.2,
                "threshold_value": 95.0,
                "severity": "P3",
            }
        ),
        # Escalating critical transition -> MUST NOT suppress
        normalize_alert_event(
            {
                "event_id": "E-3",
                "timestamp": "2026-10-10 12:02:00",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "node_id": "cw-node-001",
                "gpu_id": "cw-node-001-gpu-0",
                "alert_type": "GPU_THERMAL_TLIMIT_BREACH",
                "alert_category": "THERMAL_COOLING",
                "metric_name": "hbm_memory_temp_c",
                "observed_value": 98.5,
                "threshold_value": 95.0,
                "severity": "P1",
            }
        ),
    ]
    active, suppressed = deduplicate_alerts(raw, window_seconds=300)
    assert len(suppressed) == 1
    assert suppressed[0]["event_id"] == "E-2"
    assert [a["event_id"] for a in active] == ["E-1", "E-3"]


def test_agent4_correlation_merges_cdu_cascade_and_separates_independent_faults():
    # Cascade: CDU drop + GPU temp + throttle + secondary XID on same CDU/rack -> 1 group
    # Independent simultaneous fault on different node + storage category -> MUST remain separate group!
    alerts = [
        normalize_alert_event(
            {
                "event_id": "C-1",
                "timestamp": "2026-10-12 08:00:00",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "cdu_id": "cdu-01",
                "node_id": "cw-node-001",
                "gpu_id": "cw-node-001-gpu-0",
                "alert_type": "CDU_COOLANT_FLOW_DROP",
                "alert_category": "THERMAL_COOLING",
                "metric_name": "cdu_flow_rate_lpm",
                "observed_value": 1.3,
                "threshold_value": 1.9,
                "severity": "P1",
                "active_job_id": "job-0001",
                "job_throttled_flag": "YES",
            }
        ),
        normalize_alert_event(
            {
                "event_id": "C-2",
                "timestamp": "2026-10-12 08:00:45",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "cdu_id": "cdu-01",
                "node_id": "cw-node-002",
                "gpu_id": "cw-node-002-gpu-1",
                "alert_type": "GPU_THERMAL_TLIMIT_BREACH",
                "alert_category": "THERMAL_COOLING",
                "metric_name": "hbm_memory_temp_c",
                "observed_value": 97.4,
                "threshold_value": 95.0,
                "severity": "P1",
            }
        ),
        normalize_alert_event(
            {
                "event_id": "C-3",
                "timestamp": "2026-10-12 08:01:10",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "cdu_id": "cdu-01",
                "node_id": "cw-node-001",
                "gpu_id": "cw-node-001-gpu-2",
                "alert_type": "XID_CRITICAL_ERROR",
                "alert_category": "GPU_HARDWARE",
                "metric_name": "xid_error_code",
                "observed_value": 79.0,
                "threshold_value": 1.0,
                "severity": "P1",
            }
        ),
        # Independent simultaneous fault in a different rack/CDU and storage domain
        normalize_alert_event(
            {
                "event_id": "IND-1",
                "timestamp": "2026-10-12 08:00:20",
                "cluster_id": "cw-cls-05",
                "rack_id": "rack-10",
                "cdu_id": "cdu-05",
                "node_id": "cw-node-025",
                "gpu_id": "cw-node-025-gpu-0",
                "alert_type": "NVME_RDMA_LATENCY_SPIKE",
                "alert_category": "STORAGE_NETWORK",
                "metric_name": "nvme_p99_latency_ms",
                "observed_value": 38.0,
                "threshold_value": 12.0,
                "severity": "P2",
            }
        ),
    ]
    groups = correlate_alerts_into_groups(alerts, window_seconds=360)
    assert len(groups) == 2
    sizes = sorted(len(g) for g in groups)
    assert sizes == [1, 3]


def test_agent4_full_pipeline_idempotency_recurrence_escalation_and_api(app_client):
    with _fresh_session() as db:
        raw_burst = [
            {
                "event_id": "TEST-IDEM-1",
                "timestamp": "2026-10-26 10:00:00",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "cdu_id": "cdu-01",
                "node_id": "cw-node-001",
                "gpu_id": "cw-node-001-gpu-4",
                "alert_type": "CDU_COOLANT_FLOW_DROP",
                "alert_category": "THERMAL_COOLING",
                "metric_name": "cdu_flow_rate_lpm",
                "observed_value": 1.2,
                "threshold_value": 1.9,
                "severity": "P1",
                "job_throttled_flag": "YES",
            },
            {
                "event_id": "TEST-IDEM-DUP",
                "timestamp": "2026-10-26 10:00:30",
                "cluster_id": "cw-cls-01",
                "rack_id": "rack-01",
                "cdu_id": "cdu-01",
                "node_id": "cw-node-001",
                "gpu_id": "cw-node-001-gpu-4",
                "alert_type": "CDU_COOLANT_FLOW_DROP",
                "alert_category": "THERMAL_COOLING",
                "metric_name": "cdu_flow_rate_lpm",
                "observed_value": 1.2,
                "threshold_value": 1.9,
                "severity": "P1",
            },
        ]
        res1 = run_alert_triage_cycle(
            tick_id=999,
            sim_timestamp_utc="2026-10-26 10:00:30",
            raw_alerts=raw_burst,
            db=db,
            cfg=AlertTriageConfig(),
        )
        db.commit()
        assert res1["new_incidents"] == 1
        assert res1["suppressed_duplicates"] == 1
        assert res1["new_tickets"] == 1

        # Replay exact same event_ids -> strict idempotency (0 new incidents/tickets)
        res2 = run_alert_triage_cycle(
            tick_id=999,
            sim_timestamp_utc="2026-10-26 10:01:00",
            raw_alerts=raw_burst,
            db=db,
        )
        assert res2["ingested"] == 0
        assert res2["new_incidents"] == 0

        # Unknown evidence stays honest ("UNKNOWN" category, lower confidence)
        # Advancing simulated clock by 60m (>15m P1 SLA) also auto-escalates TKT-01601 here!
        res_unk = run_alert_triage_cycle(
            tick_id=1000,
            sim_timestamp_utc="2026-10-26 11:00:00",
            raw_alerts=[
                {
                    "event_id": "TEST-UNKNOWN-1",
                    "timestamp": "2026-10-26 11:00:00",
                    "cluster_id": "cw-cls-02",
                    "rack_id": "rack-04",
                    "cdu_id": "cdu-02",
                    "node_id": "cw-node-008",
                    "alert_type": "GENERIC_INFRA_ALERT",
                    "alert_category": "UNKNOWN",
                    "severity": "P3",
                }
            ],
            db=db,
        )
        assert res_unk["new_incidents"] == 1
        assert res_unk["escalated_overdue"] >= 1
        unk_inc = db.query(IncidentModel).order_by(IncidentModel.incident_id.desc()).first()
        assert unk_inc.root_cause_category == "UNKNOWN"
        assert unk_inc.confidence_score < 0.6

        # Verify SLA breach flag persisted on the overdue P1 ticket
        p1_tkt = (
            db.query(RepairTicketModel)
            .filter(RepairTicketModel.severity == "P1", RepairTicketModel.sla_breach_flag.is_(True))
            .order_by(RepairTicketModel.ticket_id.desc())
            .first()
        )
        assert p1_tkt is not None
        assert p1_tkt.escalation_flag is True
        assert p1_tkt.external_ticket_confirmed is False

    # Verify HTTP API routes + RBAC + Acknowledge + Human-Approval Resolve
    r_in = app_client.post(
        "/api/auth/signin",
        json={"email": "demo@coreweave-ai.ops", "password": "DemoOperator!2026"},
    )
    assert r_in.status_code == 200
    headers = {"Authorization": f"Bearer {r_in.json()['access_token']}"}

    ov = app_client.get("/api/alert-triage/overview", headers=headers)
    assert ov.status_code == 200
    body = ov.json()
    assert body["kpis"]["total_alerts"] >= 13500
    assert body["kpis"]["noise_reduction_pct"] > 50.0

    # Acknowledge a ticket and attempt resolve without human_approved on critical incident
    open_tkt = next((t for t in body["open_tickets"] if t["ticket_status"] == "OPEN"), body["open_tickets"][0])
    r_ack = app_client.post(
        f"/api/alert-triage/tickets/{open_tkt['ticket_id']}/acknowledge",
        json={"notes": "Assigned engineer investigating"},
        headers=headers,
    )
    assert r_ack.status_code == 200
    assert r_ack.json()["acknowledged_by"] == "demo@coreweave-ai.ops"

    crit_inc = next((i for i in body["active_incidents"] if i["requires_human_approval"] and i["resolution_status"] != "RESOLVED"), None)
    if crit_inc:
        r_no_hitl = app_client.post(
            f"/api/alert-triage/incidents/{crit_inc['incident_id']}/resolve",
            json={"resolution_action": "Test close", "human_approved": False},
            headers=headers,
        )
        assert r_no_hitl.status_code == 400

        r_yes_hitl = app_client.post(
            f"/api/alert-triage/incidents/{crit_inc['incident_id']}/resolve",
            json={"resolution_action": "Verified cooling & hardware green", "human_approved": True},
            headers=headers,
        )
        assert r_yes_hitl.status_code == 200
        assert r_yes_hitl.json()["resolution_status"] == "RESOLVED"
