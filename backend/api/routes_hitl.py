"""Protected REST endpoints for HITL approval workflow and on-demand LLM synthesis."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from backend.agents.alert_triage import generate_incident_brief_with_llm
from backend.agents.node_failure import diagnose_node_with_llm
from backend.agents.power_thermal import synthesize_cooling_tradeoff_with_llm
from backend.core.auth import get_current_user, require_roles
from backend.core.database import UserModel, get_db
from backend.core.datasets import get_dataset_repo
from backend.core.hitl import decide_hitl_action, execute_hitl_action
from backend.core.models_hitl import HITLActionModel
from backend.core.models_triage_billing import AlertEventModel, IncidentModel, RunbookModel
from backend.core.schemas import (
    CoolingSynthesisResponse,
    HITLActionSchema,
    HITLDecisionRequest,
    HITLQueueOverviewResponse,
    IncidentBriefResponse,
    NodeDiagnosticResponse,
)
from backend.orchestrator.engine import get_ops_engine

router = APIRouter(prefix="/api", tags=["HITL & Agent Synthesis"])


@router.get("/hitl/actions", response_model=HITLQueueOverviewResponse)
def list_hitl_actions(
    status: Optional[str] = Query(default=None),
    agent_name: Optional[str] = Query(default=None),
    entity_id: Optional[str] = Query(default=None),
    limit: int = Query(default=80, ge=1, le=300),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> HITLQueueOverviewResponse:
    q = db.query(HITLActionModel)
    if status:
        q = q.filter(HITLActionModel.status == status)
    if agent_name:
        q = q.filter(HITLActionModel.agent_name == agent_name)
    if entity_id:
        q = q.filter(HITLActionModel.entity_id == entity_id)
    rows = q.order_by(desc(HITLActionModel.requested_at)).limit(limit).all()

    pending_cnt = db.query(func.count(HITLActionModel.action_id)).filter(HITLActionModel.status == "PENDING").scalar() or 0
    approved_cnt = db.query(func.count(HITLActionModel.action_id)).filter(HITLActionModel.status == "APPROVED").scalar() or 0
    executed_cnt = db.query(func.count(HITLActionModel.action_id)).filter(HITLActionModel.status == "EXECUTED").scalar() or 0
    rejected_cnt = db.query(func.count(HITLActionModel.action_id)).filter(HITLActionModel.status == "REJECTED").scalar() or 0
    total_rev = (
        db.query(func.coalesce(func.sum(HITLActionModel.estimated_revenue_protected_usd), 0.0))
        .filter(HITLActionModel.status == "EXECUTED")
        .scalar()
        or 0.0
    )
    total_hours = (
        db.query(func.coalesce(func.sum(HITLActionModel.gpu_hours_saved), 0.0))
        .filter(HITLActionModel.status == "EXECUTED")
        .scalar()
        or 0.0
    )

    return HITLQueueOverviewResponse(
        pending_count=int(pending_cnt),
        approved_count=int(approved_cnt),
        executed_count=int(executed_cnt),
        rejected_count=int(rejected_cnt),
        total_revenue_protected_usd=round(float(total_rev), 2),
        total_gpu_hours_saved=round(float(total_hours), 2),
        actions=[HITLActionSchema.model_validate(r) for r in rows],
    )


@router.post("/hitl/actions/{action_id}/decide", response_model=HITLActionSchema)
def decide_hitl_route(
    action_id: str,
    payload: HITLDecisionRequest,
    user: UserModel = Depends(require_roles("operator", "admin")),
    db: Session = Depends(get_db),
) -> HITLActionSchema:
    try:
        rec = decide_hitl_action(
            db,
            action_id=action_id,
            decision=payload.decision,
            actor_email=user.email,
            actor_role=user.role,
            notes=payload.notes,
            execute_immediately=payload.execute_immediately,
        )
    except ValueError as exc:
        msg = str(exc)
        raise HTTPException(status_code=404 if "not found" in msg.lower() else 400, detail=msg) from exc

    get_ops_engine().broadcast_live_snapshot()
    return HITLActionSchema.model_validate(rec)


@router.post("/hitl/actions/{action_id}/execute", response_model=HITLActionSchema)
def execute_hitl_route(
    action_id: str,
    user: UserModel = Depends(require_roles("operator", "admin")),
    db: Session = Depends(get_db),
) -> HITLActionSchema:
    try:
        rec = execute_hitl_action(
            db,
            action_id=action_id,
            actor_email=user.email,
            actor_role=user.role,
        )
    except ValueError as exc:
        msg = str(exc)
        raise HTTPException(status_code=404 if "not found" in msg.lower() else 400, detail=msg) from exc

    get_ops_engine().broadcast_live_snapshot()
    return HITLActionSchema.model_validate(rec)


@router.post("/agents/node-failure/{node_id}/diagnose", response_model=NodeDiagnosticResponse)
async def diagnose_node_route(
    node_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NodeDiagnosticResponse:
    engine = get_ops_engine()
    match = next((n for n in engine.latest_nf if n.node_id == node_id), None)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found in active tick.")
    return await diagnose_node_with_llm(match, db=db)


@router.post("/agents/power-thermal/{rack_id}/synthesize", response_model=CoolingSynthesisResponse)
async def synthesize_cooling_route(
    rack_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CoolingSynthesisResponse:
    engine = get_ops_engine()
    match = next((r for r in engine.latest_pt if r.rack_id == rack_id), None)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Rack '{rack_id}' not found in active tick.")
    return await synthesize_cooling_tradeoff_with_llm(match, db=db)


@router.post("/alert-triage/incidents/{incident_id}/brief", response_model=IncidentBriefResponse)
async def generate_incident_brief_route(
    incident_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IncidentBriefResponse:
    inc = db.get(IncidentModel, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
    alerts = (
        db.query(AlertEventModel)
        .filter(AlertEventModel.incident_id == incident_id)
        .order_by(AlertEventModel.timestamp)
        .all()
    )
    rb = db.get(RunbookModel, inc.runbook_id) if inc.runbook_id else None
    repo = get_dataset_repo()
    return await generate_incident_brief_with_llm(
        inc=inc,
        alerts=alerts,
        runbook=rb,
        repo=repo,
        db=db,
    )
