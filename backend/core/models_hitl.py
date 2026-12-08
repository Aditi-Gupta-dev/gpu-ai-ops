"""SQLAlchemy ORM models for unified HITL approval workflows, runtime asset locks, and Incident Briefs.

Uses additive tables in `coreweave_ops.db` so existing tables and data stay 100% intact.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class HITLActionModel(Base):
    """Unified Human-in-the-Loop approval state machine: PENDING -> APPROVED/REJECTED -> EXECUTED."""

    __tablename__ = "hitl_actions"

    action_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(180), unique=True, index=True, nullable=False)
    tick_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(24), index=True, nullable=False)  # node | rack | incident
    entity_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), index=True, default="PENDING", nullable=False)

    proposed_payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    estimated_revenue_protected_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    gpu_hours_saved: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    goodput_preserved_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    rationale_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    llm_diagnosis_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    decided_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_result: Mapped[str] = mapped_column(Text, default="", nullable=False)


class AssetRuntimeStateModel(Base):
    """Persists immediate node/rack state overrides after HITL action creation or execution."""

    __tablename__ = "asset_runtime_states"

    entity_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(24), index=True, nullable=False)  # node | rack
    lock_state: Mapped[str] = mapped_column(
        String(40), index=True, default="NONE", nullable=False
    )  # NONE | PENDING_HITL | CORDONED_DRAINED | QUARANTINED | COOLING_ADJUSTED | FAILOVER_CONTAINED
    active_hitl_action_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    cooling_pump_offset_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    inlet_temp_trim_c: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    workload_shift_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_by: Mapped[str] = mapped_column(String(160), default="system", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class IncidentBriefModel(Base):
    """Stores structured 4-part LLM or deterministic Incident Briefs + read-only diagnostic check logs."""

    __tablename__ = "incident_briefs"

    incident_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("incidents.incident_id"), primary_key=True
    )
    blast_radius_scope: Mapped[str] = mapped_column(String(32), default="NODE", nullable=False)
    revenue_burn_usd_per_min: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    estimated_revenue_at_risk_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    gpu_hours_saved: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    diagnostic_checks_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    root_cause_hypothesis: Mapped[str] = mapped_column(Text, default="", nullable=False)
    blast_radius_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    remediation_runbook_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    executive_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    used_llm: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="deterministic", nullable=False)
    model: Mapped[str] = mapped_column(String(128), default="deterministic", nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
