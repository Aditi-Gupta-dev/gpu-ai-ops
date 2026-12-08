"""FastAPI application entrypoint with autonomous lifespan startup."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routes_alert_triage import router as alert_triage_router
from backend.api.routes_auth import router as auth_router
from backend.api.routes_hitl import router as hitl_router
from backend.api.routes_lifecycle import router as lifecycle_router
from backend.api.routes_llm import router as llm_router
from backend.api.routes_ml import router as ml_router
from backend.api.routes_ops import router as ops_router
from backend.api.routes_reports import router as reports_router
from backend.core.auth import ensure_demo_users
from backend.core.config import get_settings
from backend.core.database import SessionLocal, init_db
from backend.orchestrator.engine import get_ops_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        ensure_demo_users(db)
    finally:
        db.close()

    engine = get_ops_engine()
    await engine.start()
    try:
        yield
    finally:
        await engine.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Autonomous Multi-Agent GPU Data Center AI Operations Platform",
        lifespan=lifespan,
    )

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth_router)
    app.include_router(llm_router)
    app.include_router(ml_router)
    app.include_router(ops_router)
    app.include_router(hitl_router)
    app.include_router(lifecycle_router)
    app.include_router(reports_router)
    app.include_router(alert_triage_router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name}

    return app


app = create_app()
