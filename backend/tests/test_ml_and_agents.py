"""Unit & integration tests for ML models, guardrails, baselines, sensor separation, and quarantines."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.agents.node_failure import (
    enforce_node_guardrails,
    suggest_zero_disruption_repair_window,
)
from backend.agents.power_thermal import classify_power_thermal_row, compute_rack_baseline
from backend.agents.test_orchestrator import evaluate_test_run, get_generation_nccl_target
from backend.core.database import Base, QuarantineRecordModel
from backend.core.datasets import get_dataset_repo
from backend.ml.train import ensure_models_loaded


def test_ml_time_based_backtest_metrics():
    """Verify both real-time and 72h future models train with chronological split & solid metrics."""
    _, metrics = ensure_models_loaded()
    assert len(metrics) == 2

    rt = next(m for m in metrics if m.target == "node_agent_verdict")
    f72 = next(m for m in metrics if m.target == "failure_within_72h")

    assert rt.train_rows > 0 and rt.val_rows > 0 and rt.test_rows > 0
    assert rt.f1 >= 0.90
    assert rt.roc_auc >= 0.95

    assert f72.roc_auc >= 0.80
    assert f72.f1 >= 0.75
    assert f72.precision >= 0.70
    assert f72.recall >= 0.70


def test_agent1_deterministic_guardrails():
    """Verify all mandatory Agent 1 hardware guardrails trigger deterministically."""
    base = {
        "xid_error_code": 0,
        "xid_error_category": "None_Healthy",
        "hbm_remapped_rows": 10,
        "pcie_replay_per_min": 0.5,
        "ib_port_rate_gbps": 400,
        "nvlink_crc_flit_errors": 2,
    }
    assert enforce_node_guardrails(base) == []

    for xid in (48, 64, 74, 79, 95):
        r = enforce_node_guardrails({**base, "xid_error_code": xid})
        assert any(f"Xid {xid}" in msg for msg in r)

    # Benign Xids 63 and 94 must NOT trigger hard guardrail fail
    for benign_xid in (63, 94):
        assert enforce_node_guardrails({**base, "xid_error_code": benign_xid}) == []

    assert any("490" in m for m in enforce_node_guardrails({**base, "hbm_remapped_rows": 490}))
    assert any("8.0" in m for m in enforce_node_guardrails({**base, "pcie_replay_per_min": 8.5}))
    assert any("400 Gbps" in m for m in enforce_node_guardrails({**base, "ib_port_rate_gbps": 200}))


def test_agent1_zero_disruption_repair_slot_scheduling():
    """Verify repair window picks zero-disruption idle or post-job slots from active_job_schedules."""
    repo = get_dataset_repo()
    idle = suggest_zero_disruption_repair_window(
        node_id="cw-node-001",
        timestamp_utc="2026-10-01 00:00:00",
        active_job_id="IDLE_NO_JOB",
        repo=repo,
        immediate_fault=False,
    )
    assert idle.disruption_risk == "ZERO_DISRUPTION"

    # job-0001 is HIGH / interruptible=NO / Platinum_Reserved ending 2026-10-03 09:00:00
    platinum = suggest_zero_disruption_repair_window(
        node_id="cw-node-001",
        timestamp_utc="2026-10-02 00:00:00",
        active_job_id="job-0001",
        repo=repo,
        immediate_fault=False,
    )
    assert platinum.disruption_risk == "PROTECTED_WAIT_FOR_END"
    assert platinum.recommended_window_start_utc == "2026-10-03 09:00:00"

    # job-0002 is interruptible=YES
    interruptible = suggest_zero_disruption_repair_window(
        node_id="cw-node-002",
        timestamp_utc="2026-10-02 00:00:00",
        active_job_id="job-0002",
        repo=repo,
        immediate_fault=False,
    )
    assert interruptible.disruption_risk == "LOW_IMPACT_CHECKPOINT"


def test_agent2_hierarchical_baselines_and_sensor_fault_separation():
    """Verify 3-tier baseline fallback and explicit separation of sensor faults vs thermal emergencies."""
    repo = get_dataset_repo()
    df = repo.power_thermal_df

    b_rack = compute_rack_baseline(df, "rack-01", "H100_SXM5_80GB", "Air_InRow")
    assert b_rack.baseline_source == "rack_id_specific"

    b_arch = compute_rack_baseline(df, "rack-999-unknown", "H100_SXM5_80GB", "Air_InRow")
    assert b_arch.baseline_source == "gpu_model_and_cooling_arch"

    b_fleet = compute_rack_baseline(df, "rack-999-unknown", "UNKNOWN_GPU", "AlienCooling")
    assert b_fleet.baseline_source == "fleet_fallback"

    # Sensor fault row: impossible -12.5 inlet or 0.0 liquid flow while GPU/HBM/TLIMIT healthy
    sensor_fault_row = df[df["scenario_type"] == "Sensor_Fault_False_Spike"].iloc[0].to_dict()
    ev_sensor = classify_power_thermal_row(sensor_fault_row, b_rack)
    assert ev_sensor.is_sensor_fault is True
    assert ev_sensor.is_real_thermal_emergency is False
    assert ev_sensor.severity == "SENSOR_FAULT"
    assert ev_sensor.narrative.verdict == "SENSOR_FAULT"

    # Real thermal emergency row: TLIMIT <= -2 or HBM >= 95
    real_thermal_row = df[df["scenario_type"] == "Manifold_Leak_Sudden_Pressure_Drop"].iloc[0].to_dict()
    ev_thermal = classify_power_thermal_row(real_thermal_row, b_rack)
    assert ev_thermal.is_sensor_fault is False
    assert ev_thermal.is_real_thermal_emergency is True
    assert ev_thermal.severity == "CRITICAL"
    assert ev_thermal.predicted_verdict == "FAIL"


def test_agent3_gates_fabric_only_fail_and_persistent_quarantine():
    """Verify generation NCCL targets, fabric-only fail gate, retries, and SQLite quarantine persistence."""
    repo = get_dataset_repo()
    assert get_generation_nccl_target("H100_SXM5_80GB", "cw-node-001", repo) == 450.0
    assert get_generation_nccl_target("GB200_NVL72", "cw-node-003", repo) == 800.0

    # Isolated in-memory SQLite session for quarantine persistence verification
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    SessionTest = sessionmaker(bind=eng)

    with SessionTest() as db:
        # 1. Fabric-only failure: NCCL 96.5% (>=92%), DCGM PASS, Agents 1&2 PASS, BUT ib_fabric_healthy_pct = 93.75%
        fabric_only_row = {
            "run_id": "TO-TEST-FABRIC",
            "timestamp_utc": "2026-10-05 12:00:00",
            "region": "US-EAST-01 (NJ)",
            "cluster_id": "cw-cls-01",
            "node_id": "cw-node-001",
            "gpu_id": "cw-node-001-gpu-1",
            "gpu_model": "H100_SXM5_80GB",
            "nodes_tested": 8,
            "total_gpus_tested": 64,
            "lifecycle_stage": "Day1_Test_Acceptance",
            "firmware_version_match": "YES",
            "firmware_zap_status": "PASS",
            "seatrial_passive_status": "PASS",
            "dcgm_diag_level": "Level_4",
            "dcgm_diag_result": "PASS",
            "nccl_allreduce_busbw_gbps": 434.25,
            "nccl_target_busbw_gbps": 450.0,
            "nccl_efficiency_pct": 96.5,
            "ib_fabric_healthy_pct": 93.75,
            "burn_in_duration_hrs": 24.0,
            "burn_in_sdc_errors": 0,
            "retry_count": 0,
            "is_repeat_offender": "NO",
            "target_sla_hours": 36.0,
            "elapsed_bringup_hours": 24.0,
            "sla_status": "ON_TRACK",
            "node_failure_agent_verdict": "PASS",
            "power_thermal_agent_verdict": "PASS",
            "failed_nodes_count": 1,
        }
        res_fabric = evaluate_test_run(fabric_only_row, db=db, repo=repo)
        db.commit()
        assert res_fabric.predicted_cluster_verdict == "FAIL"
        assert res_fabric.cluster_held is True
        assert any("InfiniBand" in g for g in res_fabric.gate_failures)

        # Held node is persisted in triage queue as CLUSTER_HELD
        held_rec = db.get(QuarantineRecordModel, "cw-node-001")
        assert held_rec is not None and held_rec.status == "CLUSTER_HELD"

        # 2. Transient retry up to 2 passes cleanly
        retry_pass_row = {
            **fabric_only_row,
            "run_id": "TO-TEST-RETRY-PASS",
            "node_id": "cw-node-002",
            "ib_fabric_healthy_pct": 100.0,
            "retry_count": 2,
        }
        res_retry = evaluate_test_run(retry_pass_row, db=db, repo=repo)
        assert res_retry.predicted_cluster_verdict == "PASS"
        assert res_retry.auto_retried is True

        # 3. Repeat offender (retry >= 3) triggers persistent QUARANTINED status across subsequent clean runs
        repeat_row = {
            **fabric_only_row,
            "run_id": "TO-TEST-REPEAT",
            "node_id": "cw-node-010",
            "ib_fabric_healthy_pct": 100.0,
            "dcgm_diag_result": "FAIL",
            "retry_count": 3,
            "is_repeat_offender": "YES",
        }
        res_q = evaluate_test_run(repeat_row, db=db, repo=repo)
        db.commit()
        assert res_q.predicted_cluster_verdict == "FAIL"
        assert res_q.quarantined_persisted is True

        # Even if a later run on cw-node-010 reports clean metrics, SQLite Quarantine Lock keeps it blocked!
        clean_later_row = {
            **fabric_only_row,
            "run_id": "TO-TEST-STILL-LOCKED",
            "node_id": "cw-node-010",
            "ib_fabric_healthy_pct": 100.0,
            "retry_count": 0,
            "is_repeat_offender": "NO",
        }
        res_locked = evaluate_test_run(clean_later_row, db=db, repo=repo)
        assert res_locked.predicted_cluster_verdict == "FAIL"
        assert res_locked.quarantined_persisted is True
        assert any("Quarantine" in g for g in res_locked.gate_failures)
