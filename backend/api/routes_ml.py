"""API routes for Agent 1 Self-Learning ML status, retraining, and version rollback."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.core.auth import get_current_user, require_roles
from backend.core.database import SessionLocal, UserModel, get_db
from backend.core.schemas import MLModelVersionSchema, MLSelfLearningStatusResponse
from backend.ml.self_learning import (
    get_self_learning_status,
    rollback_model_version,
    run_self_learning_retrain,
)

router = APIRouter(prefix="/api/ml", tags=["Self-Learning ML"])


@router.get("/status", response_model=MLSelfLearningStatusResponse)
def ml_self_learning_status(
    db: Session = Depends(get_db),
    _: UserModel = Depends(get_current_user),
) -> MLSelfLearningStatusResponse:
    """Return active model version, replay buffer stats, version history, and recent feedback samples."""
    return get_self_learning_status(db)


@router.post("/retrain")
def trigger_manual_retrain(
    user: UserModel = Depends(require_roles("compute_sre", "operator", "admin")),
) -> dict:
    """Trigger immediate replay-buffer retraining evaluated against frozen golden holdout."""
    result = run_self_learning_retrain(
        db_factory=SessionLocal,
        trigger_reason=f"MANUAL_TRIGGER ({user.email})",
        force=True,
    )
    return result


@router.post("/rollback/{version_tag}", response_model=MLModelVersionSchema)
def rollback_version(
    version_tag: str,
    db: Session = Depends(get_db),
    user: UserModel = Depends(require_roles("operator", "admin")),
) -> MLModelVersionSchema:
    """Roll back live Agent 1 ensemble to an earlier saved model version."""
    try:
        ver = rollback_model_version(db, version_tag, actor_email=user.email)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return MLModelVersionSchema.model_validate(ver)
