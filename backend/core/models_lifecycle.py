"""SQLAlchemy ORM model for End-to-End Incident & Restoration Lifecycle Story Mode."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class EntityLifecycleStateModel(Base):
    """Persists deterministic incident restoration lifecycle per GPU node or rack."""

    __tablename__ = "entity_lifecycle_states"

    lifecycle_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(24), default="node", nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), default="cw-cls-01", nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), default="rack-01", nullable=False)
    gpu_model: Mapped[str] = mapped_column(String(64), default="H100_SXM5_80GB", nullable=False)
    scenario_kind: Mapped[str] = mapped_column(String(48), default="auto_recovery", nullable=False)

    stage: Mapped[str] = mapped_column(
        String(40), index=True, default="ALERT_RAISED", nullable=False
    )  # ALERT_RAISED | REMEDIATING | BENCHMARK_TESTING | RESOLVED | MANUAL_INTERVENTION_NEEDED
    lock_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    just_restored: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    alert_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    alert_metric: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    alert_observed: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    alert_threshold: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    active_gpu_count: Mapped[int] = mapped_column(Integer, default=8, nullable=False)
    revenue_at_risk_usd_per_min: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    estimated_revenue_protected_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    gpu_hours_saved: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    remediation_action: Mapped[str] = mapped_column(Text, default="", nullable=False)
    benchmarks_passed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    benchmarks_total_count: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    benchmark_results_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    stage_narratives_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    stage_timeline_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    final_outcome_brief: Mapped[str] = mapped_column(Text, default="", nullable=False)
    next_human_step: Mapped[str] = mapped_column(Text, default="", nullable=False)

    escalation_ticket_id: Mapped[str] = mapped_column(String(48), default="", nullable=False)
    hitl_action_id: Mapped[str] = mapped_column(String(48), default="", nullable=False)
    human_decision: Mapped[str] = mapped_column(String(48), default="", nullable=False)

    used_llm: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="deterministic", nullable=False)
    model: Mapped[str] = mapped_column(String(128), default="deterministic", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
