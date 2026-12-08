"""SQLAlchemy ORM models for Agent 1 Self-Learning Feedback Loop and Model Registry."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MLFeedbackSampleModel(Base):
    __tablename__ = "ml_feedback_samples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    feedback_id: Mapped[str] = mapped_column(String(48), unique=True, index=True, nullable=False)
    captured_at: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    timestamp_utc: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    region: Mapped[str] = mapped_column(String(64), default="US-EAST", nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    gpu_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False)
    gpu_count: Mapped[int] = mapped_column(Integer, default=8, nullable=False)
    part_age_days: Mapped[int] = mapped_column(Integer, default=180, nullable=False)
    manufacturing_batch_id: Mapped[str] = mapped_column(String(64), default="BATCH-STD", nullable=False)
    prior_repair_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_job_id: Mapped[str] = mapped_column(String(64), default="IDLE_NO_JOB", nullable=False)
    node_uptime_hours: Mapped[float] = mapped_column(Float, default=120.0, nullable=False)
    gpu_temp_c: Mapped[float] = mapped_column(Float, default=62.0, nullable=False)
    gpu_power_w: Mapped[float] = mapped_column(Float, default=380.0, nullable=False)
    xid_error_code: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sram_dbe_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    hbm_remapped_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    row_remap_pending_flag: Mapped[str] = mapped_column(String(8), default="NO", nullable=False)
    pcie_replay_per_min: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    pcie_link_gen_width: Mapped[str] = mapped_column(String(32), default="Gen5_x16", nullable=False)
    nvlink_crc_flit_errors: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    nvlink_active_links: Mapped[int] = mapped_column(Integer, default=18, nullable=False)
    ib_port_rate_gbps: Mapped[int] = mapped_column(Integer, default=400, nullable=False)
    ib_symbol_errors_15m: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gpu_utilization_pct: Mapped[float] = mapped_column(Float, default=75.0, nullable=False)
    source_event_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    source_ref_id: Mapped[str] = mapped_column(String(64), default="", index=True, nullable=False)
    resolution_strategy: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    operator_verdict: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    verified_y_realtime: Mapped[int] = mapped_column(Integer, nullable=False)
    verified_y_72h: Mapped[int] = mapped_column(Integer, nullable=False)
    prior_verified_fault_fixes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    prior_false_positive_clears: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sample_weight: Mapped[float] = mapped_column(Float, default=1.5, nullable=False)
    consumed_in_version: Mapped[str] = mapped_column(String(32), default="", index=True, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MLModelVersionModel(Base):
    __tablename__ = "ml_model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_tag: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    trigger_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    training_rows_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    feedback_rows_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    realtime_f1: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    realtime_roc_auc: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    future_72h_f1: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    future_72h_roc_auc: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    promotion_status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)  # ACTIVE | ARCHIVED | REJECTED_REGRESSION
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    bundle_path: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
