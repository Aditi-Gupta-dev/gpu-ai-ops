"""Protected operational API routes for Dashboard, 3 Agents, Engine, Glossary, WS, and SSE."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.agents.test_orchestrator import GPU_GENERATION_SPECS
from backend.core.audit_log import write_triage_audit_log
from backend.core.auth import decode_token, get_current_user, require_roles
from backend.core.database import (
    AlertOutboxModel,
    AutonomousDecisionModel,
    QuarantineRecordModel,
    SessionLocal,
    UserModel,
    get_db,
)
from backend.ml.self_learning import maybe_trigger_auto_retrain, record_fix_feedback
from backend.core.datasets import get_dataset_repo
from backend.core.hitl import get_pending_action_map, get_runtime_state_map
from backend.core.lifecycle import get_lifecycle_state_map, overlay_lifecycle_on_node_tile
from backend.core.models_hitl import AssetRuntimeStateModel
from backend.core.revenue import COLOR_HEALTHY
from backend.core.schemas import (
    AlertOutboxItem,
    AutonomousDecisionSchema,
    DashboardOverviewResponse,
    EngineControlRequest,
    EngineStatusResponse,
    NodeFailureScoreResult,
    PowerThermalEvaluationResult,
    QuarantineRecordSchema,
    RackBaselineSummary,
    TestOrchestrationResult,
)
from backend.orchestrator.engine import get_ops_engine

router = APIRouter(prefix="/api", tags=["AI Operations"])


class NodeFailureViewResponse(BaseModel):
    tick_id: int
    sim_timestamp_utc: str
    total_nodes: int
    critical_count: int
    warning_72h_count: int
    healthy_count: int
    nodes: list[NodeFailureScoreResult]


class PowerThermalViewResponse(BaseModel):
    tick_id: int
    sim_timestamp_utc: str
    read_only_guarantee: str = "READ_ONLY_OBSERVE_AND_ALERT_ONLY"
    total_racks: int
    thermal_emergencies: int
    sensor_faults: int
    throttled_jobs: int
    avg_energy_kwh_per_gpu_hr: float
    evaluations: list[PowerThermalEvaluationResult]
    baselines: list[RackBaselineSummary]
    outbox_alerts: list[AlertOutboxItem]


class TestOrchestrationViewResponse(BaseModel):
    tick_id: int
    sim_timestamp_utc: str
    generation_specs: dict[str, dict[str, float]]
    total_runs_in_tick: int
    passed_runs: int
    failed_runs: int
    auto_retried_runs: int
    runs: list[TestOrchestrationResult]
    triage_queue: list[QuarantineRecordSchema]


@router.get("/dashboard/overview", response_model=DashboardOverviewResponse)
def get_dashboard_overview(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardOverviewResponse:
    return get_ops_engine().build_dashboard_overview(db)


@router.get("/engine/status", response_model=EngineStatusResponse)
def get_engine_status(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EngineStatusResponse:
    return get_ops_engine().get_status(db)


@router.post("/engine/control", response_model=EngineStatusResponse)
async def control_engine(
    payload: EngineControlRequest,
    _: UserModel = Depends(require_roles("operator", "admin")),
    db: Session = Depends(get_db),
) -> EngineStatusResponse:
    engine = get_ops_engine()
    if payload.action == "step_once":
        await engine.step_once(advance=True)
        return engine.get_status(db)
    if payload.action == "reset_replay":
        engine.set_control("reset_replay")
        await engine.step_once(advance=False)
        return engine.get_status(db)
    return engine.set_control(payload.action, speed_multiplier=payload.speed_multiplier)


@router.get("/agents/node-failure", response_model=NodeFailureViewResponse)
def get_node_failure_view(
    only_at_risk: bool = Query(default=False),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NodeFailureViewResponse:
    engine = get_ops_engine()
    rt_map = get_runtime_state_map(db)
    pend_map = get_pending_action_map(db)
    lc_map = get_lifecycle_state_map(db)

    enriched: list[NodeFailureScoreResult] = []
    for n in engine.latest_nf:
        rt = rt_map.get(n.node_id)
        pend = pend_map.get(n.node_id)
        lock_state = (
            rt.lock_state
            if (rt is not None and rt.lock_state != "NONE")
            else ("PENDING_HITL" if pend else "NONE")
        )
        updates: dict[str, Any] = {
            "hitl_lock_state": lock_state,
            "pending_hitl_action_id": pend.action_id if pend else (rt.active_hitl_action_id if rt else None),
        }
        if lock_state in ("CORDONED_DRAINED", "FAILOVER_CONTAINED"):
            updates.update(
                {
                    "node_failure_risk_score": 8.0,
                    "estimated_revenue_at_risk_usd": 0.0,
                    "gpu_hours_at_risk": 0.0,
                    "severity_tier": "HEALTHY",
                    "tile_hex": COLOR_HEALTHY,
                }
            )
        lc = lc_map.get(n.node_id)
        if lc is not None:
            lc_ov = overlay_lifecycle_on_node_tile(lc)
            for k in (
                "severity",
                "severity_tier",
                "tile_hex",
                "node_failure_risk_score",
                "estimated_revenue_at_risk_usd",
                "gpu_hours_at_risk",
                "hitl_lock_state",
                "pending_hitl_action_id",
                "lifecycle_stage",
                "lifecycle_progress",
                "lifecycle_just_restored",
            ):
                if k in lc_ov:
                    updates[k] = lc_ov[k]
        enriched.append(n.model_copy(update=updates))

    nodes = enriched
    if only_at_risk:
        nodes = [n for n in nodes if n.severity != "OK" or n.predicted_failure_within_72h == 1]
    return NodeFailureViewResponse(
        tick_id=engine.current_tick,
        sim_timestamp_utc=engine.sim_timestamp_utc,
        total_nodes=len(enriched),
        critical_count=sum(1 for n in enriched if n.severity == "CRITICAL" and n.hitl_lock_state != "CORDONED_DRAINED"),
        warning_72h_count=sum(
            1 for n in enriched if n.severity == "WARNING" or n.predicted_failure_within_72h == 1
        ),
        healthy_count=sum(1 for n in enriched if n.severity == "OK" or n.hitl_lock_state == "CORDONED_DRAINED"),
        nodes=nodes,
    )


@router.get("/agents/node-failure/history/{node_id}")
def get_node_failure_history(
    node_id: str,
    _: UserModel = Depends(get_current_user),
) -> dict[str, Any]:
    engine = get_ops_engine()
    repo = get_dataset_repo()
    hist_df = repo.get_nf_history_up_to(engine.current_tick)
    sub = hist_df[hist_df["node_id"] == node_id].sort_values("timestamp_utc")
    if sub.empty:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")
    points = [
        {
            "timestamp_utc": str(r["timestamp_utc"]),
            "gpu_temp_c": float(r["gpu_temp_c"]),
            "gpu_power_w": float(r["gpu_power_w"]),
            "hbm_remapped_rows": int(r["hbm_remapped_rows"]),
            "pcie_replay_per_min": float(r["pcie_replay_per_min"]),
            "nvlink_crc_flit_errors": int(r["nvlink_crc_flit_errors"]),
            "ib_symbol_errors_15m": int(r["ib_symbol_errors_15m"]),
            "xid_error_code": int(r["xid_error_code"]),
        }
        for r in sub.tail(24).to_dict(orient="records")
    ]
    return {"node_id": node_id, "points": points}


@router.get("/agents/power-thermal", response_model=PowerThermalViewResponse)
def get_power_thermal_view(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PowerThermalViewResponse:
    engine = get_ops_engine()
    rt_map = get_runtime_state_map(db)
    pend_map = get_pending_action_map(db)

    evals: list[PowerThermalEvaluationResult] = []
    for e in engine.latest_pt:
        rt = rt_map.get(e.rack_id)
        pend = pend_map.get(e.rack_id)
        lock_state = (
            rt.lock_state
            if (rt is not None and rt.lock_state != "NONE")
            else ("PENDING_HITL" if pend else "NONE")
        )
        updates: dict[str, Any] = {
            "hitl_lock_state": lock_state,
            "pending_hitl_action_id": pend.action_id if pend else (rt.active_hitl_action_id if rt else None),
        }
        if lock_state in ("COOLING_ADJUSTED", "FAILOVER_CONTAINED"):
            updates.update(
                {
                    "throttling_risk_score": round(max(10.0, e.throttling_risk_score - 55.0), 1),
                    "severity_tier": "HEALTHY",
                    "tile_hex": COLOR_HEALTHY,
                }
            )
        evals.append(e.model_copy(update=updates))

    outbox_rows = (
        db.query(AlertOutboxModel).order_by(desc(AlertOutboxModel.id)).limit(30).all()
    )
    avg_energy = (
        round(sum(e.energy_kwh_per_gpu_hr for e in evals) / len(evals), 3) if evals else 0.0
    )
    return PowerThermalViewResponse(
        tick_id=engine.current_tick,
        sim_timestamp_utc=engine.sim_timestamp_utc,
        total_racks=len(evals),
        thermal_emergencies=sum(1 for e in evals if e.is_real_thermal_emergency and e.hitl_lock_state != "COOLING_ADJUSTED"),
        sensor_faults=sum(1 for e in evals if e.is_sensor_fault),
        throttled_jobs=sum(1 for e in evals if e.job_throttled_flag == "YES"),
        avg_energy_kwh_per_gpu_hr=avg_energy,
        evaluations=evals,
        baselines=list(engine.rack_baselines.values()),
        outbox_alerts=[AlertOutboxItem.model_validate(a) for a in outbox_rows],
    )


@router.get("/agents/power-thermal/history/{rack_id}")
def get_power_thermal_history(
    rack_id: str,
    _: UserModel = Depends(get_current_user),
) -> dict[str, Any]:
    engine = get_ops_engine()
    repo = get_dataset_repo()
    pt_idx = engine.current_tick % len(repo.pt_timestamps)
    cutoff_ts = repo.pt_timestamps[pt_idx]
    sub = repo.power_thermal_df[
        (repo.power_thermal_df["rack_id"] == rack_id)
        & (repo.power_thermal_df["timestamp_utc"] <= cutoff_ts)
    ].sort_values("timestamp_utc")
    if sub.empty:
        raise HTTPException(status_code=404, detail=f"Rack '{rack_id}' not found.")
    baseline = engine.rack_baselines.get(rack_id)
    points = [
        {
            "timestamp_utc": str(r["timestamp_utc"]),
            "gpu_core_temp_c": float(r["gpu_core_temp_c"]),
            "hbm_memory_temp_c": float(r["hbm_memory_temp_c"]),
            "thermal_margin_tlimit_c": float(r["thermal_margin_tlimit_c"]),
            "cdu_flow_rate_lpm": float(r["cdu_flow_rate_lpm"]),
            "cdu_pressure_drop_kpa": float(r["cdu_pressure_drop_kpa"]),
            "rack_power_draw_kw": float(r["rack_power_draw_kw"]),
            "rack_power_cap_kw": float(r["rack_power_cap_kw"]),
            "energy_kwh_per_gpu_hr": float(r["energy_kwh_per_gpu_hr"]),
            "baseline_gpu_temp_c": baseline.mean_gpu_core_temp_c if baseline else 68.0,
            "baseline_flow_lpm": baseline.mean_cdu_flow_lpm if baseline else 2.5,
        }
        for r in sub.tail(30).to_dict(orient="records")
    ]
    return {
        "rack_id": rack_id,
        "baseline": baseline.model_dump() if baseline else None,
        "points": points,
    }


@router.get("/agents/test-orchestration", response_model=TestOrchestrationViewResponse)
def get_test_orchestration_view(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TestOrchestrationViewResponse:
    engine = get_ops_engine()
    runs = engine.latest_to
    triage_rows = (
        db.query(QuarantineRecordModel)
        .filter(QuarantineRecordModel.status.in_(["QUARANTINED", "CLUSTER_HELD"]))
        .order_by(QuarantineRecordModel.status.desc(), desc(QuarantineRecordModel.failure_streak))
        .all()
    )
    return TestOrchestrationViewResponse(
        tick_id=engine.current_tick,
        sim_timestamp_utc=engine.sim_timestamp_utc,
        generation_specs=GPU_GENERATION_SPECS,
        total_runs_in_tick=len(runs),
        passed_runs=sum(1 for r in runs if r.predicted_cluster_verdict == "PASS"),
        failed_runs=sum(1 for r in runs if r.predicted_cluster_verdict == "FAIL"),
        auto_retried_runs=sum(1 for r in runs if r.auto_retried),
        runs=runs,
        triage_queue=[QuarantineRecordSchema.model_validate(q) for q in triage_rows],
    )


@router.post("/quarantines/{node_id}/release", response_model=QuarantineRecordSchema)
def release_quarantine(
    node_id: str,
    user: UserModel = Depends(require_roles("operator", "admin")),
    db: Session = Depends(get_db),
) -> QuarantineRecordSchema:
    rec = db.get(QuarantineRecordModel, node_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"No triage/quarantine record for '{node_id}'.")
    rec.status = "CLEARED"
    rec.failure_streak = 0
    rec.reason = f"Cleared after repair verification by {user.email}"
    rec.plain_explanation = f"Engineer {user.full_name} cleared {node_id} back to active testing."
    rec.last_updated_at = datetime.now(timezone.utc)
    rt = db.get(AssetRuntimeStateModel, node_id)
    if rt is not None:
        rt.lock_state = "NONE"
        rt.active_hitl_action_id = ""
        rt.updated_by = user.email
    write_triage_audit_log(
        db,
        event_type="QUARANTINE_RELEASED",
        actor_type="OPERATOR",
        actor_id=user.email,
        actor_role=user.role,
        cluster_id=rec.cluster_id,
        node_id=node_id,
        previous_state="QUARANTINED",
        new_state="CLEARED",
        resolution_strategy="POST_REPAIR_VERIFICATION_CLEAR",
        summary=f"Node {node_id} released from quarantine by {user.email}; pre-fix state logged for ML feedback.",
    )
    record_fix_feedback(
        db,
        node_id=node_id,
        source_event_type="QUARANTINE_RELEASED",
        source_ref_id=f"QREL-{node_id}-{int(datetime.now(timezone.utc).timestamp())}",
        resolution_strategy="POST_REPAIR_VERIFICATION_CLEAR",
        operator_verdict="FALSE_POSITIVE_TRANSIENT",
        notes=rec.reason,
        commit=False,
    )
    db.commit()
    maybe_trigger_auto_retrain(db, db_factory=SessionLocal, trigger_reason="AUTO_FEEDBACK_THRESHOLD")
    db.refresh(rec)
    get_ops_engine().broadcast_live_snapshot()
    return QuarantineRecordSchema.model_validate(rec)


@router.get("/decisions", response_model=list[AutonomousDecisionSchema])
def list_decisions(
    limit: int = Query(default=50, ge=1, le=200),
    agent_name: Optional[str] = Query(default=None),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AutonomousDecisionSchema]:
    q = db.query(AutonomousDecisionModel)
    if agent_name:
        q = q.filter(AutonomousDecisionModel.agent_name == agent_name)
    rows = q.order_by(desc(AutonomousDecisionModel.id)).limit(limit).all()
    return [AutonomousDecisionSchema.model_validate(r) for r in rows]


@router.get("/glossary")
def get_glossary(_: UserModel = Depends(get_current_user)) -> dict[str, Any]:
    repo = get_dataset_repo()
    dictionary_rows = repo.data_dictionary_df.to_dict(orient="records")
    return {"entries": dictionary_rows}


@router.websocket("/ws/live")
async def websocket_live_updates(websocket: WebSocket, token: str = Query(...)) -> None:
    try:
        decode_token(token, expected_type="access")
    except HTTPException:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    engine = get_ops_engine()
    queue = engine.subscribe()
    try:
        db = next(get_db())
        try:
            initial = engine.build_dashboard_overview(db)
        finally:
            db.close()
        await websocket.send_text(
            json.dumps(
                {"event": "initial_snapshot", "overview": initial.model_dump(mode="json")},
                default=str,
            )
        )
        while True:
            msg = await queue.get()
            await websocket.send_text(msg)
    except WebSocketDisconnect:
        pass
    finally:
        engine.unsubscribe(queue)


@router.get("/stream/live")
async def sse_live_updates(token: str = Query(...)) -> StreamingResponse:
    decode_token(token, expected_type="access")
    engine = get_ops_engine()
    queue = engine.subscribe()

    async def event_stream():
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield f"data: {json.dumps({'event': 'heartbeat', 'tick': engine.current_tick})}\n\n"
        finally:
            engine.unsubscribe(queue)

    return StreamingResponse(event_stream(), media_type="text/event-stream")
