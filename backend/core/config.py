"""Application configuration loaded via Pydantic v2 Settings."""

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime settings for the Autonomous GPU Data Center AI Operations Platform."""

    model_config = SettingsConfigDict(
        env_file=str(WORKSPACE_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="CoreWeave Autonomous GPU DC AI Ops")
    environment: str = Field(default="development")

    jwt_secret: str = Field(
        default="coreweave-dev-jwt-secret-key-at-least-32-bytes-long-2026"
    )
    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)

    demo_operator_email: str = Field(default="demo@coreweave-ai.ops")
    demo_operator_name: str = Field(default="Alex Rivera (Demo Operator)")
    demo_operator_password: str = Field(default="DemoOperator!2026")
    demo_compute_sre_email: str = Field(default="compute-sre@coreweave-ai.ops")
    demo_compute_sre_name: str = Field(default="Priya Nair (Compute & Fabric SRE)")
    demo_compute_sre_password: str = Field(default="ComputeSRE!2026")
    demo_facilities_ops_email: str = Field(default="facilities-ops@coreweave-ai.ops")
    demo_facilities_ops_name: str = Field(default="Marcus Vance (Cooling & Facilities Ops)")
    demo_facilities_ops_password: str = Field(default="FacilitiesOps!2026")
    demo_admin_email: str = Field(default="admin@coreweave-ai.ops")
    demo_admin_name: str = Field(default="Dr. Maya Chen (Cluster Admin)")
    demo_admin_password: str = Field(default="AdminCluster!2026")
    demo_finance_email: str = Field(default="finance@coreweave-ai.ops")
    demo_finance_name: str = Field(default="Elena Park (Finance Controller)")
    demo_finance_password: str = Field(default="FinanceApprove!2026")

    database_url: str = Field(
        default=f"sqlite:///{(WORKSPACE_ROOT / 'backend' / 'data' / 'coreweave_ops.db').as_posix()}"
    )
    dataset_dir: Path = Field(default=WORKSPACE_ROOT)
    model_dir: Path = Field(default=WORKSPACE_ROOT / "backend" / "ml" / "artifacts")

    autonomous_boot_enabled: bool = Field(default=True)
    autonomous_tick_interval_sec: float = Field(default=4.0, ge=0.5, le=60.0)
    autonomous_speed_multiplier: float = Field(default=1.0, ge=0.25, le=10.0)

    llm_provider: str = Field(default="groq")
    llm_api_key: Optional[str] = Field(default=None)
    groq_api_key: Optional[str] = Field(default=None)
    llm_base_url: str = Field(default="https://api.groq.com/openai/v1")
    llm_model: str = Field(default="llama-3.3-70b-versatile")
    llm_bypass_ssl: bool = Field(default=False)

    openai_api_key: Optional[str] = Field(default=None)
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    openai_model: str = Field(default="gpt-4o-mini")

    alert_webhook_url: Optional[str] = Field(default=None)
    alert_email_from: str = Field(default="ai-ops-guardian@coreweave-sim.local")
    alert_email_to: str = Field(default="datacenter-sre@coreweave-sim.local")

    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    settings = Settings()
    settings.model_dir.mkdir(parents=True, exist_ok=True)
    data_dir = WORKSPACE_ROOT / "backend" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return settings
