"""SQLAlchemy database engine, session management, and persistent ORM models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Generator

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from backend.core.config import get_settings


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Base ORM class."""


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="operator", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class QuarantineRecordModel(Base):
    __tablename__ = "quarantines"

    node_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    failure_streak: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    plain_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class AutonomousDecisionModel(Base):
    __tablename__ = "autonomous_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tick_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    sim_timestamp_utc: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    verdict: Mapped[str] = mapped_column(String(64), nullable=False)
    plain_title: Mapped[str] = mapped_column(String(255), nullable=False)
    what_happened: Mapped[str] = mapped_column(Text, nullable=False)
    everyday_analogy: Mapped[str] = mapped_column(Text, nullable=False)
    why_it_matters: Mapped[str] = mapped_column(Text, nullable=False)
    what_agent_did_automatically: Mapped[str] = mapped_column(Text, nullable=False)
    narrative_verdict: Mapped[str] = mapped_column(String(32), nullable=False)
    technical_payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AlertOutboxModel(Base):
    __tablename__ = "alert_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tick_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    timestamp_utc: Mapped[str] = mapped_column(String(64), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    fault_classification: Mapped[str] = mapped_column(String(128), nullable=False)
    plain_summary: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="DISPATCHED_SIMULATED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EngineStateModel(Base):
    __tablename__ = "engine_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    current_tick: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    paused: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    speed_multiplier: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    sim_timestamp_utc: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    fleet_health_score: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class LLMConfigModel(Base):
    __tablename__ = "llm_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), default="groq", nullable=False)
    api_key: Mapped[str] = mapped_column(Text, default="", nullable=False)
    base_url: Mapped[str] = mapped_column(
        String(512), default="https://api.groq.com/openai/v1", nullable=False
    )
    model: Mapped[str] = mapped_column(
        String(128), default="llama-3.3-70b-versatile", nullable=False
    )
    bypass_ssl: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


def build_engine(database_url: str | None = None):
    url = database_url or get_settings().database_url
    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}
    eng = create_engine(url, connect_args=connect_args, future=True)
    if is_sqlite:
        is_memory = ":memory:" in url

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _conn_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA busy_timeout=30000")
            if not is_memory:
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()

    return eng


engine = build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def init_db(custom_engine=None) -> None:
    """Create all database tables and idempotently migrate existing SQLite columns."""
    import backend.core.models_hitl  # noqa: F401
    import backend.core.models_lifecycle  # noqa: F401
    import backend.core.models_ml_feedback  # noqa: F401
    import backend.core.models_triage_billing  # noqa: F401

    target_engine = custom_engine or engine
    Base.metadata.create_all(bind=target_engine)

    # Idempotent SQLite column migrations for existing deployments
    migrations: dict[str, list[tuple[str, str]]] = {
        "incidents": [
            ("resolution_mode", "VARCHAR(32) NOT NULL DEFAULT 'MANUAL_RBAC'"),
            ("resolution_strategy", "VARCHAR(64) NOT NULL DEFAULT 'GPU_DRAIN_RESET_OR_RMA'"),
            ("assigned_rbac_role", "VARCHAR(32) NOT NULL DEFAULT 'compute_sre'"),
            ("auto_resolved_at", "VARCHAR(32) NOT NULL DEFAULT ''"),
        ],
        "repair_tickets": [
            ("resolution_mode", "VARCHAR(32) NOT NULL DEFAULT 'MANUAL_RBAC'"),
            ("resolution_strategy", "VARCHAR(64) NOT NULL DEFAULT 'GPU_DRAIN_RESET_OR_RMA'"),
            ("assigned_rbac_role", "VARCHAR(32) NOT NULL DEFAULT 'compute_sre'"),
            ("completed_by", "VARCHAR(120) NOT NULL DEFAULT ''"),
        ],
    }
    with target_engine.begin() as conn:
        for table_name, cols in migrations.items():
            existing_rows = conn.exec_driver_sql(f"PRAGMA table_info({table_name})").fetchall()
            existing_cols = {str(r[1]) for r in existing_rows}
            for col_name, col_def in cols:
                if col_name not in existing_cols:
                    conn.exec_driver_sql(
                        f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}"
                    )


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
