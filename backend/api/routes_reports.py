"""Reports & Audit Log endpoints (JSON / CSV / Markdown export + ML backtest summary)."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.agents.alert_triage import compute_alert_triage_kpis
from backend.core.auth import get_current_user
from backend.core.database import (
    AutonomousDecisionModel,
    QuarantineRecordModel,
    UserModel,
    get_db,
)
from backend.core.datasets import get_dataset_repo
from backend.core.schemas import (
    AutonomousDecisionSchema,
    QuarantineRecordSchema,
    SystemReportResponse,
)
from backend.ml.train import ensure_models_loaded
from backend.orchestrator.engine import get_ops_engine

router = APIRouter(prefix="/api/reports", tags=["Reports & Audit"])


def _build_report(db: Session) -> SystemReportResponse:
    engine = get_ops_engine()
    repo = get_dataset_repo()
    _, ml_metrics = ensure_models_loaded()

    pt_df = repo.power_thermal_df
    throttled_df = pt_df[pt_df["job_throttled_flag"] == "YES"]
    by_arch = (
        pt_df.groupby("cooling_architecture")["energy_kwh_per_gpu_hr"]
        .mean()
        .round(3)
        .to_dict()
    )
    by_model = (
        pt_df.groupby("gpu_model")["energy_kwh_per_gpu_hr"]
        .mean()
        .round(3)
        .to_dict()
    )

    to_df = repo.test_orchestration_df
    pass_rate = round(float((to_df["cluster_validation_verdict"] == "PASS").mean() * 100.0), 2)
    readiness_by_model = (
        to_df.groupby("gpu_model")["cluster_validation_verdict"]
        .apply(lambda s: round(float((s == "PASS").mean() * 100.0), 2))
        .to_dict()
    )

    quarantines = (
        db.query(QuarantineRecordModel)
        .order_by(desc(QuarantineRecordModel.last_updated_at))
        .limit(50)
        .all()
    )
    decisions = (
        db.query(AutonomousDecisionModel)
        .order_by(desc(AutonomousDecisionModel.id))
        .limit(100)
        .all()
    )

    return SystemReportResponse(
        generated_at=datetime.now(timezone.utc),
        engine_status=engine.get_status(db),
        ml_metrics=ml_metrics,
        throttling_impact={
            "total_pt_readings": int(len(pt_df)),
            "throttled_readings": int(len(throttled_df)),
            "throttled_pct": round(float(len(throttled_df) / max(1, len(pt_df)) * 100.0), 2),
            "top_fault_causes": throttled_df["thermal_power_fault_class"]
            .value_counts()
            .head(5)
            .to_dict(),
        },
        energy_efficiency={
            "fleet_avg_kwh_per_gpu_hr": round(float(pt_df["energy_kwh_per_gpu_hr"].mean()), 3),
            "fleet_avg_pue": round(float(pt_df["facility_pue"].mean()), 3),
            "by_cooling_architecture": by_arch,
            "by_gpu_model": by_model,
        },
        cluster_readiness={
            "overall_pass_rate_pct": pass_rate,
            "total_runs_evaluated": int(len(to_df)),
            "pass_rate_by_gpu_model_pct": readiness_by_model,
            "sla_breakdown": to_df["sla_status"].value_counts().to_dict(),
        },
        quarantine_summary=[QuarantineRecordSchema.model_validate(q) for q in quarantines],
        recent_decisions=[AutonomousDecisionSchema.model_validate(d) for d in decisions],
        alert_triage_summary=compute_alert_triage_kpis(db).model_dump(),
        usage_billing_summary={},
    )


@router.get("/summary", response_model=SystemReportResponse)
def get_report_summary(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SystemReportResponse:
    return _build_report(db)


@router.get("/export")
def export_report(
    format: Literal["json", "csv", "markdown"] = Query(default="json"),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    report = _build_report(db)

    if format == "json":
        return Response(
            content=report.model_dump_json(indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="coreweave-ai-ops-report.json"'
            },
        )

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "decision_id",
                "tick_id",
                "sim_timestamp_utc",
                "agent_name",
                "entity_id",
                "cluster_id",
                "severity",
                "verdict",
                "plain_title",
                "what_happened",
                "what_agent_did_automatically",
            ]
        )
        for d in report.recent_decisions:
            writer.writerow(
                [
                    d.id,
                    d.tick_id,
                    d.sim_timestamp_utc,
                    d.agent_name,
                    d.entity_id,
                    d.cluster_id,
                    d.severity,
                    d.verdict,
                    d.plain_title,
                    d.what_happened,
                    d.what_agent_did_automatically,
                ]
            )
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="coreweave-ai-ops-audit.csv"'
            },
        )

    # Markdown summary report (15-year-old friendly + technical KPIs)
    lines = [
        "# CoreWeave Autonomous GPU Data Center Operations Report",
        f"- **Generated (UTC)**: {report.generated_at.isoformat()}",
        f"- **Current Simulation Tick**: #{report.engine_status.current_tick} ({report.engine_status.sim_timestamp_utc})",
        f"- **Fleet Health Score**: {report.engine_status.fleet_health_score} / 100",
        "",
        "## 1. AI Model Accuracy (Strict Time-Based Backtest)",
    ]
    for m in report.ml_metrics:
        lines.append(
            f"- **{m.model_name}** (`{m.target}`): Precision={m.precision:.3f}, "
            f"Recall={m.recall:.3f}, F1={m.f1:.3f}, ROC-AUC={m.roc_auc:.3f}"
        )
    lines.extend(
        [
            "",
            "## 2. Cooling, Power & Throttling Impact",
            f"- Throttled Job Readings: {report.throttling_impact['throttled_readings']} / "
            f"{report.throttling_impact['total_pt_readings']} ({report.throttling_impact['throttled_pct']}%)",
            f"- Fleet Average Energy: {report.energy_efficiency['fleet_avg_kwh_per_gpu_hr']} kWh/GPU-hr "
            f"(Avg PUE: {report.energy_efficiency['fleet_avg_pue']})",
            "",
            "## 3. Cluster Bring-Up Readiness",
            f"- Overall Launch Pass Rate: {report.cluster_readiness['overall_pass_rate_pct']}%",
            f"- Active Quarantines / Holds: {len([q for q in report.quarantine_summary if q.status != 'CLEARED'])}",
            "",
            "## 4. Agent 4 — Alert Triage Summary",
            f"- Active Incidents: {report.alert_triage_summary.get('active_incidents', 0)} (P1 Critical: {report.alert_triage_summary.get('critical_incidents', 0)})",
            f"- Duplicate Alerts Suppressed: {report.alert_triage_summary.get('duplicate_alerts_suppressed', 0)} (Noise Reduction: {report.alert_triage_summary.get('noise_reduction_pct', 0)}%)",
            "",
            "## 5. Latest Autonomous Agent Story Log",
        ]
    )
    for d in report.recent_decisions[:15]:
        lines.append(f"- **[{d.agent_name}] {d.plain_title}** ({d.severity}) — {d.what_agent_did_automatically}")

    return Response(
        content="\n".join(lines),
        media_type="text/markdown",
        headers={
            "Content-Disposition": 'attachment; filename="coreweave-ai-ops-report.md"'
        },
    )
