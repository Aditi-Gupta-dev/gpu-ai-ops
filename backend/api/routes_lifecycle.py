"""Protected REST API routes for End-to-End Incident & Restoration Lifecycle Story Mode."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.core.auth import get_current_user, require_roles
from backend.core.database import SessionLocal, UserModel, get_db
from backend.core.lifecycle import (
    apply_human_lifecycle_decision,
    list_lifecycle_states,
    start_lifecycle_story,
)
from backend.core.models_lifecycle import EntityLifecycleStateModel
from backend.core.schemas import (
    EntityLifecycleSchema,
    LifecycleHumanDecisionRequest,
    LifecycleTriggerRequest,
)
from backend.orchestrator.engine import get_ops_engine

router = APIRouter(prefix="/api/lifecycle", tags=["Incident Lifecycle Story Mode"])


@router.get("/states", response_model=list[EntityLifecycleSchema])
def get_all_lifecycle_states(
    limit: int = Query(default=50, ge=1, le=200),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[EntityLifecycleSchema]:
    rows = list_lifecycle_states(db, limit=limit)
    return [EntityLifecycleSchema.model_validate(r) for r in rows]


@router.get("/{entity_id}", response_model=EntityLifecycleSchema)
def get_entity_lifecycle(
    entity_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntityLifecycleSchema:
    row = (
        db.query(EntityLifecycleStateModel)
        .filter(EntityLifecycleStateModel.entity_id == entity_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail=f"No lifecycle story found for '{entity_id}'.")
    return EntityLifecycleSchema.model_validate(row)


@router.post("/trigger", response_model=EntityLifecycleSchema)
async def trigger_lifecycle_story(
    payload: LifecycleTriggerRequest,
    _: UserModel = Depends(require_roles("operator", "compute_sre", "facilities_ops", "admin")),
    db: Session = Depends(get_db),
) -> EntityLifecycleSchema:
    """Launch an alert -> auto-remediation -> 4-benchmark test suite walkthrough."""
    engine = get_ops_engine()
    row = await start_lifecycle_story(
        db,
        entity_id=payload.entity_id,
        scenario=payload.scenario,
        step_delay_sec=payload.step_delay_sec,
        custom_metrics=payload.custom_metrics,
        db_factory=SessionLocal,
        on_update=engine.broadcast_live_snapshot,
    )
    return EntityLifecycleSchema.model_validate(row)


@router.post("/{entity_id}/resolve-hitl", response_model=EntityLifecycleSchema)
def resolve_lifecycle_human_decision(
    entity_id: str,
    payload: LifecycleHumanDecisionRequest,
    user: UserModel = Depends(require_roles("operator", "compute_sre", "facilities_ops", "admin")),
    db: Session = Depends(get_db),
) -> EntityLifecycleSchema:
    """Execute direct Approve RMA, Override & Clear, or Acknowledge human decision from Story Drawer."""
    try:
        row = apply_human_lifecycle_decision(
            db,
            entity_id=entity_id,
            action=payload.action,
            actor_email=user.email,
            actor_role=user.role,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    get_ops_engine().broadcast_live_snapshot()
    return EntityLifecycleSchema.model_validate(row)
