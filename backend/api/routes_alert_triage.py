"""Protected REST API routes for Agent 4: Alert Triage Agent."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.agents.alert_triage import compute_alert_triage_kpis, enrich_incident_schema
from backend.core.audit_log import write_triage_audit_log
from backend.core.auth import get_current_user, require_roles
from backend.core.database import AutonomousDecisionModel, SessionLocal, UserModel, get_db
from backend.core.datasets import get_dataset_repo
from backend.core.hitl import get_pending_action_map, get_runtime_state_map
from backend.core.lifecycle import (
    build_incident_lifecycle_params,
    get_lifecycle_state_map,
    start_lifecycle_story,
)
from backend.core.models_triage_billing import (
    AlertCorrelationModel,
    AlertEventModel,
    IncidentEvidenceModel,
    IncidentModel,
    RepairTicketModel,
    ResourceOwnershipModel,
    RunbookModel,
    TicketHistoryModel,
    TriageAuditLogModel,
)
from backend.core.schemas import AutonomousDecisionSchema, EntityLifecycleSchema
from backend.core.schemas_triage_billing import (
    AlertCorrelationSchema,
    AlertTriageKPIs,
    AlertTriageOverviewResponse,
    IncidentDetailResponse,
    IncidentResolveRequest,
    IncidentSchema,
    NormalizedAlertSchema,
    RepairTicketSchema,
    ResourceOwnershipSchema,
    RunbookSchema,
    TicketAcknowledgeRequest,
    TicketCompleteRequest,
    TicketEscalateRequest,
    TriageAuditLogSchema,
    TriageIncidentRemediateRequest,
    TriageNodeDrillRequest,
    TriageNodeTargetItem,
    TriageTopologyTargetsResponse,
)
from backend.ml.self_learning import maybe_trigger_auto_retrain, record_fix_feedback
from backend.orchestrator.engine import get_ops_engine

router = APIRouter(prefix="/api/alert-triage", tags=["Agent 4: Alert Triage"])


def _assert_ticket_rbac(user: UserModel, tkt: RepairTicketModel) -> None:
    """Enforce 2-role RBAC queue isolation while allowing Admin & legacy Operator commanders."""
    if user.role in ("admin", "operator"):
        return
    if user.role in ("compute_sre", "facilities_ops"):
        if tkt.assigned_rbac_role != user.role:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Ticket '{tkt.ticket_id}' is assigned to RBAC role '{tkt.assigned_rbac_role}' "
                    f"(strategy: {tkt.resolution_strategy}); your role is '{user.role}'."
                ),
            )
        return
    raise HTTPException(status_code=403, detail=f"Role '{user.role}' cannot mutate repair tickets.")


@router.get("/overview", response_model=AlertTriageOverviewResponse)
def get_alert_triage_overview(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AlertTriageOverviewResponse:
    engine = get_ops_engine()
    kpis = compute_alert_triage_kpis(db)
    recent_alerts = (
        db.query(AlertEventModel).order_by(desc(AlertEventModel.timestamp)).limit(40).all()
    )
    active_incidents = (
        db.query(IncidentModel)
        .order_by(IncidentModel.resolution_status.asc(), desc(IncidentModel.first_detected_at))
        .limit(40)
        .all()
    )
    open_tickets = (
        db.query(RepairTicketModel)
        .order_by(RepairTicketModel.ticket_status.asc(), desc(RepairTicketModel.ticket_created_at))
        .limit(40)
        .all()
    )
    correlations = (
        db.query(AlertCorrelationModel).order_by(desc(AlertCorrelationModel.id)).limit(30).all()
    )
    runbooks = db.query(RunbookModel).order_by(RunbookModel.runbook_id).limit(30).all()
    ownership = db.query(ResourceOwnershipModel).order_by(ResourceOwnershipModel.owner_id).limit(40).all()
    repo = get_dataset_repo()
    rt_map = get_runtime_state_map(db)
    pend_map = get_pending_action_map(db)

    return AlertTriageOverviewResponse(
        tick_id=engine.current_tick,
        sim_timestamp_utc=engine.sim_timestamp_utc,
        kpis=kpis,
        recent_alerts=[NormalizedAlertSchema.model_validate(a) for a in recent_alerts],
        active_incidents=[
            enrich_incident_schema(i, repo=repo, runtime_states=rt_map, pending_actions=pend_map)
            for i in active_incidents
        ],
        open_tickets=[RepairTicketSchema.model_validate(t) for t in open_tickets],
        correlations=[AlertCorrelationSchema.model_validate(c) for c in correlations],
        runbooks=[RunbookSchema.model_validate(r) for r in runbooks],
        ownership=[ResourceOwnershipSchema.model_validate(o) for o in ownership],
    )


@router.get("/alerts", response_model=list[NormalizedAlertSchema])
def list_alerts(
    cluster_id: Optional[str] = Query(default=None),
    rack_id: Optional[str] = Query(default=None),
    node_id: Optional[str] = Query(default=None),
    gpu_id: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    source_agent: Optional[str] = Query(default=None),
    event_status: Optional[str] = Query(default=None),
    start_time: Optional[str] = Query(default=None),
    end_time: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[NormalizedAlertSchema]:
    q = db.query(AlertEventModel)
    if cluster_id:
        q = q.filter(AlertEventModel.cluster_id == cluster_id)
    if rack_id:
        q = q.filter(AlertEventModel.rack_id == rack_id)
    if node_id:
        q = q.filter(AlertEventModel.node_id == node_id)
    if gpu_id:
        q = q.filter(AlertEventModel.gpu_id == gpu_id)
    if severity:
        q = q.filter(AlertEventModel.severity == severity)
    if source_agent:
        q = q.filter(AlertEventModel.source_agent.contains(source_agent))
    if event_status:
        q = q.filter(AlertEventModel.event_status == event_status)
    if start_time:
        q = q.filter(AlertEventModel.timestamp >= start_time)
    if end_time:
        q = q.filter(AlertEventModel.timestamp <= end_time)
    rows = q.order_by(desc(AlertEventModel.timestamp)).limit(limit).all()
    return [NormalizedAlertSchema.model_validate(r) for r in rows]


@router.get("/incidents", response_model=list[IncidentSchema])
def list_incidents(
    cluster_id: Optional[str] = Query(default=None),
    rack_id: Optional[str] = Query(default=None),
    node_id: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[IncidentSchema]:
    q = db.query(IncidentModel)
    if cluster_id:
        q = q.filter(IncidentModel.cluster_id == cluster_id)
    if rack_id:
        q = q.filter(IncidentModel.rack_id == rack_id)
    if node_id:
        q = q.filter(IncidentModel.node_id == node_id)
    if severity:
        q = q.filter(IncidentModel.incident_severity == severity)
    if status:
        q = q.filter(IncidentModel.resolution_status == status)
    rows = q.order_by(desc(IncidentModel.first_detected_at)).limit(limit).all()
    repo = get_dataset_repo()
    rt_map = get_runtime_state_map(db)
    pend_map = get_pending_action_map(db)
    return [
        enrich_incident_schema(r, repo=repo, runtime_states=rt_map, pending_actions=pend_map)
        for r in rows
    ]


@router.get("/incidents/{incident_id}", response_model=IncidentDetailResponse)
def get_incident_detail(
    incident_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IncidentDetailResponse:
    inc = db.get(IncidentModel, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    alerts = (
        db.query(AlertEventModel)
        .filter(AlertEventModel.incident_id == incident_id)
        .order_by(AlertEventModel.timestamp)
        .all()
    )
    tickets = (
        db.query(RepairTicketModel)
        .filter(RepairTicketModel.incident_id == incident_id)
        .all()
    )
    rb = db.get(RunbookModel, inc.runbook_id) if inc.runbook_id else None
    ownership = (
        db.query(ResourceOwnershipModel)
        .filter(ResourceOwnershipModel.node_id == inc.node_id)
        .all()
    )
    corr = (
        db.query(AlertCorrelationModel)
        .filter(AlertCorrelationModel.incident_id == incident_id)
        .first()
    )
    ev_rows = (
        db.query(IncidentEvidenceModel)
        .filter(IncidentEvidenceModel.incident_id == incident_id)
        .all()
    )
    repo = get_dataset_repo()
    rt_map = get_runtime_state_map(db)
    pend_map = get_pending_action_map(db)
    return IncidentDetailResponse(
        incident=enrich_incident_schema(inc, repo=repo, runtime_states=rt_map, pending_actions=pend_map),
        alerts=[NormalizedAlertSchema.model_validate(a) for a in alerts],
        tickets=[RepairTicketSchema.model_validate(t) for t in tickets],
        runbook=RunbookSchema.model_validate(rb) if rb else None,
        ownership=[ResourceOwnershipSchema.model_validate(o) for o in ownership],
        correlation=AlertCorrelationSchema.model_validate(corr) if corr else None,
        evidence=[
            {
                "evidence_type": e.evidence_type,
                "source_agent": e.source_agent,
                "resource_id": e.resource_id,
                "detail": e.detail_json,
            }
            for e in ev_rows
        ],
    )


@router.get("/tickets", response_model=list[RepairTicketSchema])
def list_tickets(
    severity: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    resolution_mode: Optional[str] = Query(default=None),
    assigned_rbac_role: Optional[str] = Query(default=None),
    resolution_strategy: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RepairTicketSchema]:
    q = db.query(RepairTicketModel)
    if severity:
        q = q.filter(RepairTicketModel.severity == severity)
    if status:
        q = q.filter(RepairTicketModel.ticket_status == status)
    if resolution_mode:
        q = q.filter(RepairTicketModel.resolution_mode == resolution_mode)
    if assigned_rbac_role:
        q = q.filter(RepairTicketModel.assigned_rbac_role == assigned_rbac_role)
    if resolution_strategy:
        q = q.filter(RepairTicketModel.resolution_strategy == resolution_strategy)
    rows = q.order_by(desc(RepairTicketModel.ticket_created_at)).limit(limit).all()
    return [RepairTicketSchema.model_validate(r) for r in rows]


@router.get("/tickets/{ticket_id}", response_model=dict[str, Any])
def get_ticket_detail(
    ticket_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tkt = db.get(RepairTicketModel, ticket_id)
    if tkt is None:
        raise HTTPException(status_code=404, detail=f"Repair ticket '{ticket_id}' not found.")
    history = (
        db.query(TicketHistoryModel)
        .filter(TicketHistoryModel.ticket_id == ticket_id)
        .order_by(desc(TicketHistoryModel.id))
        .all()
    )
    return {
        "ticket": RepairTicketSchema.model_validate(tkt),
        "history": [
            {
                "id": h.id,
                "action": h.action,
                "actor": h.actor,
                "previous_status": h.previous_status,
                "new_status": h.new_status,
                "notes": h.notes,
                "created_at": h.created_at,
            }
            for h in history
        ],
    }


@router.post("/tickets/{ticket_id}/acknowledge", response_model=RepairTicketSchema)
def acknowledge_ticket(
    ticket_id: str,
    payload: TicketAcknowledgeRequest,
    user: UserModel = Depends(require_roles("compute_sre", "facilities_ops", "operator", "admin")),
    db: Session = Depends(get_db),
) -> RepairTicketSchema:
    tkt = db.get(RepairTicketModel, ticket_id)
    if tkt is None:
        raise HTTPException(status_code=404, detail=f"Repair ticket '{ticket_id}' not found.")
    _assert_ticket_rbac(user, tkt)

    prev = tkt.ticket_status
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    tkt.ticket_status = "IN_PROGRESS" if tkt.ticket_status == "OPEN" else tkt.ticket_status
    tkt.acknowledgement_time = now_str
    tkt.acknowledged_by = user.email

    inc = db.get(IncidentModel, tkt.incident_id)
    if inc is not None and inc.resolution_status == "OPEN":
        inc.resolution_status = "IN_PROGRESS"

    db.add(
        TicketHistoryModel(
            ticket_id=ticket_id,
            action="ACKNOWLEDGED",
            actor=f"{user.email} ({user.role})",
            previous_status=prev,
            new_status=tkt.ticket_status,
            notes=payload.notes,
        )
    )
    write_triage_audit_log(
        db,
        event_type="TICKET_ACKNOWLEDGED",
        actor_type="OPERATOR",
        actor_id=user.email,
        actor_role=user.role,
        cluster_id=inc.cluster_id if inc else "",
        rack_id=inc.rack_id if inc else "",
        node_id=inc.node_id if inc else "",
        incident_id=tkt.incident_id,
        ticket_id=ticket_id,
        previous_state=prev,
        new_state=tkt.ticket_status,
        resolution_mode=tkt.resolution_mode,
        resolution_strategy=tkt.resolution_strategy,
        assigned_rbac_role=tkt.assigned_rbac_role,
        summary=f"Ticket {ticket_id} acknowledged by {user.email} ({user.role}): {payload.notes}",
    )
    db.commit()
    db.refresh(tkt)
    return RepairTicketSchema.model_validate(tkt)


@router.post("/tickets/{ticket_id}/escalate", response_model=RepairTicketSchema)
def escalate_ticket(
    ticket_id: str,
    payload: TicketEscalateRequest,
    user: UserModel = Depends(require_roles("compute_sre", "facilities_ops", "operator", "admin")),
    db: Session = Depends(get_db),
) -> RepairTicketSchema:
    tkt = db.get(RepairTicketModel, ticket_id)
    if tkt is None:
        raise HTTPException(status_code=404, detail=f"Repair ticket '{ticket_id}' not found.")
    _assert_ticket_rbac(user, tkt)

    prev_status = tkt.ticket_status
    prev_role = tkt.assigned_rbac_role
    tkt.escalation_flag = True
    tkt.assigned_rbac_role = payload.target_role or "admin"
    tkt.resolution_strategy = "ESCALATION_COMMAND_WAR_ROOM"
    tkt.assigned_team = "Cluster Escalation Command"
    if not tkt.acknowledgement_time:
        tkt.acknowledgement_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        tkt.acknowledged_by = user.email

    inc = db.get(IncidentModel, tkt.incident_id)
    if inc is not None:
        inc.assigned_rbac_role = tkt.assigned_rbac_role
        inc.resolution_strategy = tkt.resolution_strategy

    db.add(
        TicketHistoryModel(
            ticket_id=ticket_id,
            action="ESCALATED",
            actor=f"{user.email} ({user.role})",
            previous_status=f"{prev_status}/{prev_role}",
            new_status=f"{tkt.ticket_status}/{tkt.assigned_rbac_role}",
            notes=payload.reason,
        )
    )
    write_triage_audit_log(
        db,
        event_type="TICKET_ESCALATED",
        actor_type="OPERATOR",
        actor_id=user.email,
        actor_role=user.role,
        cluster_id=inc.cluster_id if inc else "",
        rack_id=inc.rack_id if inc else "",
        node_id=inc.node_id if inc else "",
        incident_id=tkt.incident_id,
        ticket_id=ticket_id,
        previous_state=prev_role,
        new_state=tkt.assigned_rbac_role,
        resolution_mode=tkt.resolution_mode,
        resolution_strategy=tkt.resolution_strategy,
        assigned_rbac_role=tkt.assigned_rbac_role,
        summary=f"Ticket {ticket_id} escalated from {prev_role} to {tkt.assigned_rbac_role}: {payload.reason}",
    )
    db.commit()
    db.refresh(tkt)
    return RepairTicketSchema.model_validate(tkt)


@router.post("/tickets/{ticket_id}/complete", response_model=RepairTicketSchema)
def complete_ticket(
    ticket_id: str,
    payload: TicketCompleteRequest,
    user: UserModel = Depends(require_roles("compute_sre", "facilities_ops", "operator", "admin")),
    db: Session = Depends(get_db),
) -> RepairTicketSchema:
    tkt = db.get(RepairTicketModel, ticket_id)
    if tkt is None:
        raise HTTPException(status_code=404, detail=f"Repair ticket '{ticket_id}' not found.")
    _assert_ticket_rbac(user, tkt)

    prev = tkt.ticket_status
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    tkt.ticket_status = "COMPLETED"
    tkt.resolution_time = now_str
    tkt.resolution_action = payload.resolution_action
    tkt.completed_by = user.email
    if not tkt.acknowledgement_time:
        tkt.acknowledgement_time = now_str
        tkt.acknowledged_by = user.email

    inc = db.get(IncidentModel, tkt.incident_id)
    if inc is not None:
        inc.resolution_status = "RESOLVED"
        inc.resolved_at = now_str
        inc.resolution_action = payload.resolution_action

    db.add(
        TicketHistoryModel(
            ticket_id=ticket_id,
            action="COMPLETED",
            actor=f"{user.email} ({user.role})",
            previous_status=prev,
            new_status="COMPLETED",
            notes=f"{payload.resolution_action} ({payload.operator_verdict})",
        )
    )
    write_triage_audit_log(
        db,
        event_type="TICKET_COMPLETED",
        actor_type="OPERATOR",
        actor_id=user.email,
        actor_role=user.role,
        cluster_id=inc.cluster_id if inc else "",
        rack_id=inc.rack_id if inc else "",
        node_id=inc.node_id if inc else "",
        incident_id=tkt.incident_id,
        ticket_id=ticket_id,
        previous_state=prev,
        new_state="COMPLETED",
        resolution_mode=tkt.resolution_mode,
        resolution_strategy=tkt.resolution_strategy,
        assigned_rbac_role=tkt.assigned_rbac_role,
        summary=(
            f"Ticket {ticket_id} completed by {user.email} ({user.role}) "
            f"[{payload.operator_verdict}]: {payload.resolution_action}"
        ),
        details={"operator_verdict": payload.operator_verdict, "notes": payload.notes},
    )
    if inc is not None:
        record_fix_feedback(
            db,
            node_id=inc.node_id,
            source_event_type="MANUAL_TICKET_COMPLETED",
            source_ref_id=ticket_id,
            resolution_strategy=tkt.resolution_strategy,
            operator_verdict=payload.operator_verdict,
            notes=payload.notes or payload.resolution_action,
            commit=False,
        )
    db.commit()
    maybe_trigger_auto_retrain(db, db_factory=SessionLocal, trigger_reason="AUTO_FEEDBACK_THRESHOLD")
    db.refresh(tkt)
    return RepairTicketSchema.model_validate(tkt)


@router.post("/incidents/{incident_id}/resolve", response_model=IncidentSchema)
def resolve_incident(
    incident_id: str,
    payload: IncidentResolveRequest,
    user: UserModel = Depends(require_roles("compute_sre", "facilities_ops", "operator", "admin")),
    db: Session = Depends(get_db),
) -> IncidentSchema:
    inc = db.get(IncidentModel, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    if inc.requires_human_approval and not payload.human_approved:
        raise HTTPException(
            status_code=400,
            detail=f"Incident '{incident_id}' ({inc.incident_severity}) requires explicit human approval before closure.",
        )

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    inc.resolution_status = "RESOLVED"
    inc.resolved_at = now_str
    inc.resolution_action = payload.resolution_action

    # Close linked open/in-progress tickets cleanly
    linked_tickets = db.query(RepairTicketModel).filter(RepairTicketModel.incident_id == incident_id).all()
    for tkt in linked_tickets:
        if tkt.ticket_status != "RESOLVED":
            prev = tkt.ticket_status
            tkt.ticket_status = "RESOLVED"
            tkt.resolution_time = now_str
            tkt.resolution_action = payload.resolution_action
            if not tkt.acknowledgement_time:
                tkt.acknowledgement_time = now_str
                tkt.acknowledged_by = user.email
            db.add(
                TicketHistoryModel(
                    ticket_id=tkt.ticket_id,
                    action="RESOLVED_WITH_APPROVAL",
                    actor=f"{user.email} ({user.role})",
                    previous_status=prev,
                    new_status="RESOLVED",
                    notes=payload.notes or payload.resolution_action,
                )
            )
    write_triage_audit_log(
        db,
        event_type="INCIDENT_RESOLVED",
        actor_type="OPERATOR",
        actor_id=user.email,
        actor_role=user.role,
        cluster_id=inc.cluster_id,
        rack_id=inc.rack_id,
        node_id=inc.node_id,
        incident_id=inc.incident_id,
        previous_state="OPEN",
        new_state="RESOLVED",
        resolution_mode=inc.resolution_mode,
        resolution_strategy=inc.resolution_strategy,
        assigned_rbac_role=inc.assigned_rbac_role,
        summary=f"Incident {inc.incident_id} resolved by {user.email}: {payload.resolution_action}",
    )
    record_fix_feedback(
        db,
        node_id=inc.node_id,
        source_event_type="MANUAL_TICKET_COMPLETED",
        source_ref_id=inc.incident_id,
        resolution_strategy=inc.resolution_strategy,
        operator_verdict="CONFIRMED_FAULT",
        notes=payload.notes or payload.resolution_action,
        commit=False,
    )

    db.commit()
    maybe_trigger_auto_retrain(db, db_factory=SessionLocal, trigger_reason="AUTO_FEEDBACK_THRESHOLD")
    db.refresh(inc)
    return IncidentSchema.model_validate(inc)


@router.get("/metrics", response_model=dict[str, Any])
def get_alert_triage_metrics(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    kpis: AlertTriageKPIs = compute_alert_triage_kpis(db)
    # Category breakdown for analytics charts
    rows = db.query(IncidentModel.root_cause_category, IncidentModel.incident_severity).all()
    by_category: dict[str, int] = {}
    by_severity: dict[str, int] = {"P1": 0, "P2": 0, "P3": 0, "P4": 0}
    for cat, sev in rows:
        by_category[cat] = by_category.get(cat, 0) + 1
        by_severity[sev] = by_severity.get(sev, 0) + 1

    return {
        "kpis": kpis.model_dump(),
        "by_category": by_category,
        "by_severity": by_severity,
    }


@router.get("/audit", response_model=dict[str, Any])
def get_alert_triage_audit(
    limit: int = Query(default=100, ge=1, le=500),
    node_id: Optional[str] = Query(default=None),
    alert_id: Optional[str] = Query(default=None),
    incident_id: Optional[str] = Query(default=None),
    ticket_id: Optional[str] = Query(default=None),
    resolution_mode: Optional[str] = Query(default=None),
    assigned_rbac_role: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    decisions = (
        db.query(AutonomousDecisionModel)
        .filter(AutonomousDecisionModel.agent_name == "alert_triage_agent")
        .order_by(desc(AutonomousDecisionModel.id))
        .limit(limit)
        .all()
    )
    ticket_events = (
        db.query(TicketHistoryModel).order_by(desc(TicketHistoryModel.id)).limit(limit).all()
    )
    q_audit = db.query(TriageAuditLogModel)
    if node_id:
        q_audit = q_audit.filter(TriageAuditLogModel.node_id == node_id)
    if alert_id:
        q_audit = q_audit.filter(TriageAuditLogModel.alert_id == alert_id)
    if incident_id:
        q_audit = q_audit.filter(TriageAuditLogModel.incident_id == incident_id)
    if ticket_id:
        q_audit = q_audit.filter(TriageAuditLogModel.ticket_id == ticket_id)
    if resolution_mode:
        q_audit = q_audit.filter(TriageAuditLogModel.resolution_mode == resolution_mode)
    if assigned_rbac_role:
        q_audit = q_audit.filter(TriageAuditLogModel.assigned_rbac_role == assigned_rbac_role)
    if event_type:
        q_audit = q_audit.filter(TriageAuditLogModel.event_type == event_type)
    audit_rows = q_audit.order_by(desc(TriageAuditLogModel.id)).limit(limit).all()

    return {
        "triage_audit_logs": [TriageAuditLogSchema.model_validate(a) for a in audit_rows],
        "agent_decisions": [AutonomousDecisionSchema.model_validate(d) for d in decisions],
        "ticket_history": [
            {
                "id": h.id,
                "ticket_id": h.ticket_id,
                "action": h.action,
                "actor": h.actor,
                "previous_status": h.previous_status,
                "new_status": h.new_status,
                "notes": h.notes,
                "created_at": h.created_at,
            }
            for h in ticket_events
        ],
    }


@router.get("/topology-targets", response_model=TriageTopologyTargetsResponse)
def get_triage_topology_targets(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TriageTopologyTargetsResponse:
    """Return cluster & node targets enriched with live severity and open incidents for Agent 4 actions."""
    repo = get_dataset_repo()
    engine = get_ops_engine()
    lc_map = get_lifecycle_state_map(db)
    live_sev = {r.node_id: r.severity for r in engine.latest_nf}

    open_counts: dict[str, int] = {}
    for row in db.query(IncidentModel).filter(IncidentModel.resolution_status == "OPEN").all():
        open_counts[row.node_id] = open_counts.get(row.node_id, 0) + 1

    clusters = sorted({str(t.get("cluster_id") or "") for t in repo.topology_by_node.values() if t.get("cluster_id")})
    nodes: list[TriageNodeTargetItem] = []
    for node_id, topo in repo.topology_by_node.items():
        lc = lc_map.get(node_id)
        nodes.append(
            TriageNodeTargetItem(
                node_id=node_id,
                cluster_id=str(topo.get("cluster_id") or "cw-cls-01"),
                rack_id=str(topo.get("rack_id") or "rack-01"),
                gpu_model=str(topo.get("gpu_model") or "H100_SXM5_80GB"),
                gpu_count=int(topo.get("gpu_count") or 8),
                live_severity=live_sev.get(node_id, "OK"),
                lifecycle_stage=lc.stage if lc else None,
                open_incident_count=open_counts.get(node_id, 0),
            )
        )

    sev_order = {"CRITICAL": 0, "WARNING": 1, "OK": 2}
    nodes.sort(key=lambda n: (-n.open_incident_count, sev_order.get(n.live_severity, 2), n.cluster_id, n.node_id))
    return TriageTopologyTargetsResponse(clusters=clusters, nodes=nodes)


@router.post("/incidents/{incident_id}/remediate-verify", response_model=EntityLifecycleSchema)
async def remediate_and_verify_incident(
    incident_id: str,
    payload: TriageIncidentRemediateRequest,
    user: UserModel = Depends(require_roles("compute_sre", "facilities_ops", "operator", "admin")),
    db: Session = Depends(get_db),
) -> EntityLifecycleSchema:
    """Have Agent 4 execute automated recovery + 4-benchmark verification for a real Incident."""
    inc = db.get(IncidentModel, incident_id)
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    repo = get_dataset_repo()
    runbook = db.get(RunbookModel, inc.runbook_id) if inc.runbook_id else None
    scenario, custom_metrics = build_incident_lifecycle_params(
        inc,
        runbook.recommended_action if runbook else None,
        repo,
    )

    write_triage_audit_log(
        db,
        event_type="AGENT4_REMEDIATION_INITIATED",
        actor_type="OPERATOR",
        actor_id=user.email,
        actor_role=user.role,
        cluster_id=inc.cluster_id,
        rack_id=inc.rack_id,
        node_id=inc.node_id,
        incident_id=inc.incident_id,
        previous_state=inc.resolution_status,
        new_state="REMEDIATING",
        resolution_mode="AI_AUTO_RESOLVED",
        resolution_strategy=inc.resolution_strategy,
        assigned_rbac_role=inc.assigned_rbac_role,
        summary=f"Initiated Agent 4 auto-remediation & 4-benchmark verification for {inc.incident_id} ({inc.node_id}).",
    )
    db.commit()

    engine = get_ops_engine()
    row = await start_lifecycle_story(
        db,
        entity_id=inc.node_id,
        scenario=scenario,
        step_delay_sec=payload.step_delay_sec,
        custom_metrics=custom_metrics,
        db_factory=SessionLocal,
        on_update=engine.broadcast_live_snapshot,
        linked_incident_id=inc.incident_id,
    )
    return EntityLifecycleSchema.model_validate(row)


@router.post("/simulate-node-event", response_model=EntityLifecycleSchema)
async def simulate_triage_node_event(
    payload: TriageNodeDrillRequest,
    user: UserModel = Depends(require_roles("compute_sre", "facilities_ops", "operator", "admin")),
    db: Session = Depends(get_db),
) -> EntityLifecycleSchema:
    """Inject a targeted cluster/node fault or transient spike into Agent 4 and run 4-benchmark verification."""
    repo = get_dataset_repo()
    topo = repo.topology_by_node.get(payload.node_id)
    if topo is None:
        raise HTTPException(status_code=404, detail=f"Node '{payload.node_id}' not found in cluster topology.")

    cluster_id = str(topo.get("cluster_id") or "cw-cls-01")
    if payload.cluster_id and payload.cluster_id != cluster_id:
        raise HTTPException(
            status_code=400,
            detail=f"Node '{payload.node_id}' belongs to '{cluster_id}', not '{payload.cluster_id}'.",
        )

    rack_id = str(topo.get("rack_id") or "rack-01")
    cdu_id = str(topo.get("cdu_id") or "cdu-01")
    gpu_count = int(topo.get("gpu_count") or 8)
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    uid = uuid.uuid4().hex[:6].upper()
    inc_id = f"INC-T4-{uid}"
    tkt_id = f"TKT-T4-{uid}"
    alt_id = f"ALTL-T4-{uid}"
    is_fault = payload.scenario == "persistent_fault"

    inc = IncidentModel(
        incident_id=inc_id,
        idempotency_key=f"t4drill:{payload.node_id}:{uid}",
        cluster_id=cluster_id,
        rack_id=rack_id,
        node_id=payload.node_id,
        root_cause_category="GPU_HARDWARE" if is_fault else "NVLINK_INTERCONNECT",
        root_cause_description=(
            f"Uncorrectable HBM3 Double-Bit ECC + XID 95 fault detected on {payload.node_id}."
            if is_fault
            else f"Transient NVLink / PCIe replay spike (XID 63) detected on {payload.node_id}."
        ),
        confidence_score=0.96 if is_fault else 0.91,
        first_detected_at=now_str,
        resolved_at="",
        incident_severity="P1" if is_fault else "P2",
        affected_gpu_count=gpu_count,
        affected_node_count=1,
        affected_job_count=1,
        customer_impact="CUSTOMER_JOB_AT_RISK",
        downtime_minutes=0,
        resolution_status="OPEN",
        resolution_action="Pending Agent 4 automated remediation & 4-benchmark verification.",
        assigned_team="GPU Hardware Reliability" if is_fault else "Compute & Fabric SRE",
        assigned_owner="Priya Nair",
        runbook_id="RB-001" if is_fault else "RB-012",
        recurrence_flag=is_fault,
        requires_human_approval=is_fault,
        suppressed_duplicate_count=0,
        correlated_alert_count=1,
        plain_explanation=(
            f"Agent 4 triaged a critical hardware memory error on {payload.node_id} ({cluster_id}/{rack_id})."
            if is_fault
            else f"Agent 4 triaged a transient interconnect reset spike on {payload.node_id} ({cluster_id}/{rack_id})."
        ),
        resolution_mode="MANUAL_RBAC" if is_fault else "AI_AUTO_RESOLVED",
        resolution_strategy="GPU_DRAIN_RESET_OR_RMA" if is_fault else "FABRIC_LINK_SELF_HEAL_VERIFY",
        assigned_rbac_role="compute_sre",
    )
    db.add(inc)
    db.flush()

    db.add(
        AlertEventModel(
            alert_id=alt_id,
            event_id=f"EVT-T4-{uid}",
            fingerprint=f"t4:{payload.node_id}:{payload.scenario}:{uid}",
            timestamp=now_str,
            cluster_id=cluster_id,
            rack_id=rack_id,
            node_id=payload.node_id,
            gpu_id=f"{payload.node_id}-gpu-0",
            cdu_id=cdu_id,
            source_agent="node_failure_watchdog",
            source_system="DCGM/NVLink",
            alert_type="UNCONTAINED_HBM_ECC_XID95" if is_fault else "TRANSIENT_NVLINK_XID_RESET_SPIKE",
            alert_category="GPU_HARDWARE" if is_fault else "NVLINK_INTERCONNECT",
            metric_name="sram_dbe_count" if is_fault else "pcie_replay_per_min",
            observed_value=4.0 if is_fault else 9.4,
            threshold_value=0.0 if is_fault else 4.0,
            severity="P1" if is_fault else "P2",
            alert_message=inc.root_cause_description,
            active_job_id=f"job-drill-{payload.node_id[-3:]}",
            job_throttled_flag=is_fault,
            event_status="CORRELATED",
            correlation_group_id="",
            incident_id=inc_id,
        )
    )
    db.add(
        RepairTicketModel(
            ticket_id=tkt_id,
            incident_id=inc_id,
            title=f"[{'P1' if is_fault else 'P2'}] Agent 4 Triage Event on {payload.node_id} ({cluster_id})",
            description=inc.root_cause_description,
            severity="P1" if is_fault else "P2",
            affected_resources=f"{cluster_id}/{rack_id}/{payload.node_id}",
            root_cause=inc.root_cause_description,
            evidence=f"Triaged by Agent 4 via {user.email}",
            recommended_action="Run automated recovery & 4-benchmark verification.",
            assigned_team=inc.assigned_team,
            assigned_owner=inc.assigned_owner,
            runbook_id=inc.runbook_id,
            sla_target_minutes=15 if is_fault else 30,
            ticket_created_at=now_str,
            ticket_status="OPEN",
            escalation_flag=is_fault,
            sla_breach_flag=False,
            resolution_mode=inc.resolution_mode,
            resolution_strategy=inc.resolution_strategy,
            assigned_rbac_role="compute_sre",
        )
    )
    db.commit()

    engine = get_ops_engine()
    row = await start_lifecycle_story(
        db,
        entity_id=payload.node_id,
        scenario=payload.scenario,
        step_delay_sec=payload.step_delay_sec,
        db_factory=SessionLocal,
        on_update=engine.broadcast_live_snapshot,
        linked_incident_id=inc_id,
    )
    return EntityLifecycleSchema.model_validate(row)
