"""Unified Human-in-the-Loop (HITL) approval state machine and asset lock manager.

State transitions enforced deterministically:
    PENDING -> APPROVED -> EXECUTED
    PENDING -> REJECTED
No agent may execute state-changing infrastructure actions (node cordon/drain,
cooling setpoint override, rack isolation, or failover routing) without going through
this explicit operator/admin-approved state machine.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from backend.core.audit_log import write_triage_audit_log
from backend.core.database import AutonomousDecisionModel, QuarantineRecordModel, SessionLocal
from backend.core.models_hitl import AssetRuntimeStateModel, HITLActionModel
from backend.core.models_triage_billing import IncidentModel, RepairTicketModel, TicketHistoryModel
from backend.ml.self_learning import maybe_trigger_auto_retrain, record_fix_feedback


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _next_action_id(db: Session) -> str:
    last = db.query(HITLActionModel.action_id).order_by(desc(HITLActionModel.action_id)).limit(1).scalar()
    if last and isinstance(last, str) and last.startswith("HITL-"):
        try:
            num = int(last[5:]) + 1
            return f"HITL-{num:05d}"
        except ValueError:
            pass
    cnt = db.query(func.count(HITLActionModel.action_id)).scalar() or 0
    return f"HITL-{cnt + 1:05d}"


def get_runtime_state_map(db: Session) -> dict[str, AssetRuntimeStateModel]:
    """Return map of entity_id -> AssetRuntimeStateModel for instant heatmap/agent overrides."""
    rows = db.query(AssetRuntimeStateModel).all()
    return {r.entity_id: r for r in rows}


def get_pending_action_map(db: Session) -> dict[str, HITLActionModel]:
    """Return map of entity_id -> latest PENDING or APPROVED HITLActionModel."""
    rows = (
        db.query(HITLActionModel)
        .filter(HITLActionModel.status.in_(["PENDING", "APPROVED"]))
        .order_by(desc(HITLActionModel.requested_at))
        .all()
    )
    out: dict[str, HITLActionModel] = {}
    for r in rows:
        out.setdefault(r.entity_id, r)
    return out


def propose_hitl_action(
    db: Session,
    *,
    tick_id: int,
    agent_name: str,
    entity_type: str,
    entity_id: str,
    cluster_id: str,
    action_type: str,
    severity: str,
    proposed_payload: dict[str, Any],
    estimated_revenue_protected_usd: float,
    gpu_hours_saved: float,
    goodput_preserved_pct: float,
    rationale_summary: str,
    llm_diagnosis: dict[str, Any] | None = None,
) -> HITLActionModel | None:
    """Create a PENDING HITL action if one is not already active or handled for this entity/action."""
    # Check if an active PENDING/APPROVED action already exists for this entity + action_type
    active = (
        db.query(HITLActionModel)
        .filter(
            HITLActionModel.entity_id == entity_id,
            HITLActionModel.action_type == action_type,
            HITLActionModel.status.in_(["PENDING", "APPROVED"]),
        )
        .first()
    )
    if active is not None:
        # Refresh dynamic telemetry estimates without duplicating the queue item
        active.estimated_revenue_protected_usd = round(float(estimated_revenue_protected_usd), 2)
        active.gpu_hours_saved = round(float(gpu_hours_saved), 2)
        active.goodput_preserved_pct = round(float(goodput_preserved_pct), 1)
        active.proposed_payload_json = proposed_payload
        return active

    # If the asset already has an executed override active, don't re-queue the same proposal
    rt_state = db.get(AssetRuntimeStateModel, entity_id)
    if rt_state is not None and rt_state.lock_state in (
        "CORDONED_DRAINED",
        "QUARANTINED",
        "COOLING_ADJUSTED",
        "FAILOVER_CONTAINED",
    ):
        return None

    # Avoid spamming immediately after an operator explicitly rejected the same action on the same tick window
    recent_rejected = (
        db.query(HITLActionModel)
        .filter(
            HITLActionModel.entity_id == entity_id,
            HITLActionModel.action_type == action_type,
            HITLActionModel.status == "REJECTED",
            HITLActionModel.tick_id >= max(0, tick_id - 2),
        )
        .first()
    )
    if recent_rejected is not None:
        return None

    action_id = _next_action_id(db)
    idem_key = f"{agent_name}:{entity_id}:{action_type}:{action_id}"
    rec = HITLActionModel(
        action_id=action_id,
        idempotency_key=idem_key,
        tick_id=tick_id,
        agent_name=agent_name,
        entity_type=entity_type,
        entity_id=entity_id,
        cluster_id=cluster_id,
        action_type=action_type,
        severity=severity,
        status="PENDING",
        proposed_payload_json=proposed_payload,
        estimated_revenue_protected_usd=round(float(estimated_revenue_protected_usd), 2),
        gpu_hours_saved=round(float(gpu_hours_saved), 2),
        goodput_preserved_pct=round(float(goodput_preserved_pct), 1),
        rationale_summary=rationale_summary,
        llm_diagnosis_json=llm_diagnosis or {},
        requested_at=_utcnow(),
    )
    db.add(rec)

    if rt_state is None and entity_type in ("node", "rack"):
        rt_state = AssetRuntimeStateModel(
            entity_id=entity_id,
            entity_type=entity_type,
            lock_state="PENDING_HITL",
            active_hitl_action_id=action_id,
            updated_by=agent_name,
        )
        db.add(rt_state)
    elif rt_state is not None and rt_state.lock_state == "NONE":
        rt_state.lock_state = "PENDING_HITL"
        rt_state.active_hitl_action_id = action_id
        rt_state.updated_by = agent_name

    db.flush()
    return rec


def decide_hitl_action(
    db: Session,
    *,
    action_id: str,
    decision: str,
    actor_email: str,
    actor_role: str,
    notes: str = "",
    execute_immediately: bool = True,
) -> HITLActionModel:
    """Transition PENDING -> APPROVED or REJECTED; optionally execute immediately if APPROVED."""
    rec = db.get(HITLActionModel, action_id)
    if rec is None:
        raise ValueError(f"HITL action '{action_id}' not found.")
    if rec.status != "PENDING":
        raise ValueError(f"HITL action '{action_id}' is '{rec.status}' and cannot be decided from PENDING.")

    now = _utcnow()
    rec.decided_by = f"{actor_email} ({actor_role})"
    rec.decided_at = now
    rec.decision_notes = notes or f"{decision} by {actor_email}"

    if decision == "REJECTED":
        rec.status = "REJECTED"
        rt_state = db.get(AssetRuntimeStateModel, rec.entity_id)
        if rt_state is not None and rt_state.active_hitl_action_id == action_id:
            rt_state.lock_state = "NONE"
            rt_state.active_hitl_action_id = ""
            rt_state.notes = f"HITL {action_id} rejected: {rec.decision_notes}"
            rt_state.updated_by = actor_email
        db.commit()
        db.refresh(rec)
        return rec

    rec.status = "APPROVED"
    db.flush()

    if execute_immediately:
        return execute_hitl_action(db, action_id=action_id, actor_email=actor_email, actor_role=actor_role)

    db.commit()
    db.refresh(rec)
    return rec


def execute_hitl_action(
    db: Session,
    *,
    action_id: str,
    actor_email: str,
    actor_role: str,
) -> HITLActionModel:
    """Execute an APPROVED HITL action -> EXECUTED and mutate runtime infrastructure state."""
    rec = db.get(HITLActionModel, action_id)
    if rec is None:
        raise ValueError(f"HITL action '{action_id}' not found.")
    if rec.status != "APPROVED":
        raise ValueError(f"HITL action '{action_id}' must be APPROVED before execution (current: {rec.status}).")

    now = _utcnow()
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    payload = rec.proposed_payload_json or {}
    exec_msg = ""

    if rec.action_type == "CORDON_AND_DRAIN":
        node_id = str(payload.get("node_id") or rec.entity_id)
        gpu_model = str(payload.get("gpu_model") or "H100_SXM5_80GB")
        rt = db.get(AssetRuntimeStateModel, node_id)
        if rt is None:
            rt = AssetRuntimeStateModel(entity_id=node_id, entity_type="node")
            db.add(rt)
        rt.lock_state = "CORDONED_DRAINED"
        rt.active_hitl_action_id = rec.action_id
        rt.notes = f"Cordoned & gracefully drained via {rec.action_id}"
        rt.updated_by = actor_email

        q = db.get(QuarantineRecordModel, node_id)
        if q is None:
            q = QuarantineRecordModel(
                node_id=node_id,
                cluster_id=rec.cluster_id,
                gpu_model=gpu_model,
                status="QUARANTINED",
                failure_streak=1,
                total_failures=1,
                reason=f"HITL-approved cordon & drain ({rec.action_id}): {rec.rationale_summary[:180]}",
                plain_explanation=(
                    f"Operator {actor_email} approved graceful workload drain on {node_id}, "
                    f"protecting ${rec.estimated_revenue_protected_usd:,.2f}."
                ),
            )
            db.add(q)
        else:
            q.status = "QUARANTINED"
            q.reason = f"HITL-approved cordon & drain ({rec.action_id})"
            q.last_updated_at = now
        exec_msg = f"Node {node_id} cordoned and workload drained to healthy peer capacity."

    elif rec.action_type == "COOLING_SETPOINT_OVERRIDE":
        rack_id = str(payload.get("rack_id") or rec.entity_id)
        pump_delta = float(payload.get("pump_speed_delta_pct", 20.0))
        inlet_trim = float(payload.get("inlet_temp_trim_c", -2.0))
        wl_shift = float(payload.get("workload_shift_pct", 0.0))

        rt = db.get(AssetRuntimeStateModel, rack_id)
        if rt is None:
            rt = AssetRuntimeStateModel(entity_id=rack_id, entity_type="rack")
            db.add(rt)
        rt.lock_state = "COOLING_ADJUSTED"
        rt.active_hitl_action_id = rec.action_id
        rt.cooling_pump_offset_pct = pump_delta
        rt.inlet_temp_trim_c = inlet_trim
        rt.workload_shift_pct = wl_shift
        rt.notes = f"Cooling override active: pump {pump_delta:+.0f}%, inlet {inlet_trim:+.1f}°C"
        rt.updated_by = actor_email
        exec_msg = (
            f"Applied cooling setpoint override on {rack_id} "
            f"(Pump {pump_delta:+.0f}%, Inlet {inlet_trim:+.1f}°C, Shift {wl_shift:.0f}%)."
        )

    elif rec.action_type in ("QUARANTINE_AND_FAILOVER", "ESCALATE_TICKET"):
        inc_id = str(payload.get("incident_id") or rec.entity_id)
        node_id = str(payload.get("node_id") or "")
        rack_id = str(payload.get("rack_id") or "")
        for eid, etype in ((node_id, "node"), (rack_id, "rack")):
            if not eid:
                continue
            rt = db.get(AssetRuntimeStateModel, eid)
            if rt is None:
                rt = AssetRuntimeStateModel(entity_id=eid, entity_type=etype)
                db.add(rt)
            rt.lock_state = "FAILOVER_CONTAINED"
            rt.active_hitl_action_id = rec.action_id
            rt.notes = f"Contained via incident {inc_id} ({rec.action_id})"
            rt.updated_by = actor_email

        inc = db.get(IncidentModel, inc_id)
        if inc is not None:
            inc.resolution_status = "RESOLVED"
            inc.resolved_at = now_str
            inc.resolution_action = f"HITL {rec.action_id} ({rec.action_type}) executed by {actor_email}"
            tickets = db.query(RepairTicketModel).filter(RepairTicketModel.incident_id == inc_id).all()
            for tkt in tickets:
                if tkt.ticket_status != "RESOLVED":
                    prev = tkt.ticket_status
                    tkt.ticket_status = "RESOLVED"
                    tkt.resolution_time = now_str
                    tkt.resolution_action = inc.resolution_action
                    if not tkt.acknowledgement_time:
                        tkt.acknowledgement_time = now_str
                        tkt.acknowledged_by = actor_email
                    db.add(
                        TicketHistoryModel(
                            ticket_id=tkt.ticket_id,
                            action="HITL_FAILOVER_RESOLVED",
                            actor=f"{actor_email} ({actor_role})",
                            previous_status=prev,
                            new_status="RESOLVED",
                            notes=inc.resolution_action,
                        )
                    )
        exec_msg = f"Executed {rec.action_type} for {inc_id}; live burn halted and failover traffic rerouted."

    rec.status = "EXECUTED"
    rec.executed_at = now
    rec.execution_result = exec_msg

    # Record audit entry in autonomous_decisions timeline
    db.add(
        AutonomousDecisionModel(
            tick_id=rec.tick_id,
            sim_timestamp_utc=now_str,
            agent_name=rec.agent_name,
            entity_id=rec.entity_id,
            cluster_id=rec.cluster_id,
            severity="OK",
            verdict="HITL_EXECUTED",
            plain_title=f"Human-approved action executed on {rec.entity_id}",
            what_happened=exec_msg,
            everyday_analogy="Like an airline captain approving the co-pilot's route change before turning the plane.",
            why_it_matters=(
                f"Protected ${rec.estimated_revenue_protected_usd:,.2f} and saved "
                f"{rec.gpu_hours_saved:.1f} GPU-hours with audited human approval."
            ),
            what_agent_did_automatically=f"Executed {rec.action_type} ({rec.action_id}) after approval by {actor_email}.",
            narrative_verdict="ACTION_TAKEN",
            technical_payload={
                "hitl_action_id": rec.action_id,
                "action_type": rec.action_type,
                "approved_by": rec.decided_by,
                "revenue_protected_usd": rec.estimated_revenue_protected_usd,
                "gpu_hours_saved": rec.gpu_hours_saved,
            },
        )
    )
    node_for_audit = str(payload.get("node_id") or (rec.entity_id if rec.entity_type == "node" else ""))
    rack_for_audit = str(payload.get("rack_id") or (rec.entity_id if rec.entity_type == "rack" else ""))
    write_triage_audit_log(
        db,
        event_type=f"HITL_{rec.action_type}_EXECUTED",
        actor_type="OPERATOR",
        actor_id=actor_email,
        actor_role=actor_role,
        cluster_id=rec.cluster_id,
        rack_id=rack_for_audit,
        node_id=node_for_audit,
        incident_id=str(payload.get("incident_id") or (rec.entity_id if rec.entity_type == "incident" else "")),
        previous_state="APPROVED",
        new_state="EXECUTED",
        resolution_mode="MANUAL_RBAC",
        resolution_strategy=rec.action_type,
        assigned_rbac_role="facilities_ops" if rec.action_type == "COOLING_SETPOINT_OVERRIDE" else "compute_sre",
        summary=exec_msg,
        timestamp_utc=now_str,
    )
    if rec.action_type == "CORDON_AND_DRAIN" and node_for_audit:
        record_fix_feedback(
            db,
            node_id=node_for_audit,
            source_event_type="HITL_CORDON_EXECUTED",
            source_ref_id=rec.action_id,
            resolution_strategy="GPU_DRAIN_RESET_OR_RMA",
            operator_verdict="CONFIRMED_FAULT",
            notes=exec_msg,
            commit=False,
        )

    db.commit()
    maybe_trigger_auto_retrain(db, db_factory=SessionLocal, trigger_reason="AUTO_FEEDBACK_THRESHOLD")
    db.refresh(rec)
    return rec
