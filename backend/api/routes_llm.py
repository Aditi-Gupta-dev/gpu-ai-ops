"""LLM configuration (Groq default / Corporate OpenAI + SSL bypass), Copilot, Briefs & AI Triage."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.agents.alert_triage import compute_alert_triage_kpis
from backend.api.routes_reports import _build_report
from backend.core.auth import get_current_user, require_roles
from backend.core.database import QuarantineRecordModel, UserModel, get_db
from backend.core.datasets import get_dataset_repo
from backend.core.llm import (
    get_effective_llm_config,
    llm_chat,
    llm_chat_json,
    reset_llm_config,
    save_llm_config,
    test_llm_connection,
    to_config_response,
)
from backend.core.schemas import (
    CopilotAskRequest,
    CopilotAskResponse,
    ExecutiveBriefResponse,
    LLMConfigResponse,
    LLMConfigUpdateRequest,
    LLMTestRequest,
    LLMTestResponse,
    QuarantineAIReviewResponse,
)
from backend.ml.train import ensure_models_loaded
from backend.orchestrator.engine import get_ops_engine

router = APIRouter(prefix="/api", tags=["LLM & AI Copilot"])


def _build_live_fleet_context(db: Session) -> dict[str, Any]:
    engine = get_ops_engine()
    repo = get_dataset_repo()
    status = engine.get_status(db)
    _, ml_metrics = ensure_models_loaded()

    at_risk_nf = [
        {
            "node_id": n.node_id,
            "cluster_id": n.cluster_id,
            "gpu_model": n.gpu_model,
            "severity": n.severity,
            "future_72h_prob": n.future_72h_fault_prob,
            "is_lemon_batch": n.is_lemon_batch,
            "active_job_id": n.active_job_id,
            "xid": n.raw_telemetry.get("xid_error_code"),
            "hbm_remapped": n.raw_telemetry.get("hbm_remapped_rows"),
            "pcie_replay": n.raw_telemetry.get("pcie_replay_per_min"),
            "repair_window": n.repair_window.model_dump(),
            "action": n.recommended_action,
        }
        for n in engine.latest_nf
        if n.severity != "OK" or n.predicted_failure_within_72h == 1
    ][:12]

    pt_flagged = [
        {
            "rack_id": r.rack_id,
            "cdu_id": r.cdu_id,
            "cooling_arch": r.cooling_architecture,
            "severity": r.severity,
            "is_sensor_fault": r.is_sensor_fault,
            "is_real_thermal_emergency": r.is_real_thermal_emergency,
            "fault_class": r.fault_class,
            "hbm_temp_c": r.raw_telemetry.get("hbm_memory_temp_c"),
            "tlimit_c": r.raw_telemetry.get("thermal_margin_tlimit_c"),
            "rack_power_kw": r.raw_telemetry.get("rack_power_draw_kw"),
            "rack_cap_kw": r.raw_telemetry.get("rack_power_cap_kw"),
            "job_throttled": r.job_throttled_flag,
        }
        for r in engine.latest_pt
        if r.severity != "OK"
    ][:10]

    quarantines = (
        db.query(QuarantineRecordModel)
        .filter(QuarantineRecordModel.status.in_(["QUARANTINED", "CLUSTER_HELD"]))
        .order_by(desc(QuarantineRecordModel.failure_streak))
        .limit(12)
        .all()
    )

    to_pass = sum(1 for t in engine.latest_to if t.predicted_cluster_verdict == "PASS")
    to_total = max(1, len(engine.latest_to))

    return {
        "tick_id": status.current_tick,
        "sim_timestamp_utc": status.sim_timestamp_utc,
        "fleet_health_score": status.fleet_health_score,
        "node_counts": {
            "total": status.total_nodes,
            "healthy": status.healthy_nodes,
            "warning": status.warning_nodes,
            "critical": status.critical_nodes,
        },
        "bringup_summary": {
            "passed_in_tick": to_pass,
            "total_in_tick": to_total,
            "pass_rate_pct": round((to_pass / to_total) * 100.0, 1),
            "quarantined_total": status.quarantined_nodes_count,
            "cluster_held_total": status.cluster_held_nodes_count,
        },
        "at_risk_nodes_sample": at_risk_nf,
        "flagged_racks_sample": pt_flagged,
        "active_quarantines_sample": [
            {
                "node_id": q.node_id,
                "cluster_id": q.cluster_id,
                "status": q.status,
                "failure_streak": q.failure_streak,
                "reason": q.reason,
            }
            for q in quarantines
        ],
        "ml_models": [
            {"model": m.model_name, "target": m.target, "f1": m.f1, "roc_auc": m.roc_auc}
            for m in ml_metrics
        ],
        "platinum_jobs_count": int(
            (repo.active_jobs_df["sla_tier"] == "Platinum_Reserved").sum()
        ),
        "agent4_alert_triage": compute_alert_triage_kpis(db).model_dump(),
    }


def _offline_copilot_fallback(question: str, ctx: dict[str, Any], has_key: bool = False) -> str:
    nc = ctx["node_counts"]
    bs = ctx["bringup_summary"]
    at_risk = ctx["at_risk_nodes_sample"]
    racks = ctx["flagged_racks_sample"]
    quars = ctx["active_quarantines_sample"]

    lines = [
        f"**Grounded Live Snapshot (Tick #{ctx['tick_id']} • {ctx['sim_timestamp_utc']}):**",
        f"- **Fleet Health Score:** {ctx['fleet_health_score']}/100 ({nc['healthy']} healthy, {nc['warning']} watch, {nc['critical']} critical).",
        f"- **Bring-Up Readiness:** {bs['passed_in_tick']}/{bs['total_in_tick']} passed ({bs['pass_rate_pct']}%); {bs['quarantined_total']} quarantined, {bs['cluster_held_total']} cluster-held.",
    ]
    if at_risk:
        top_n = ", ".join(f"{n['node_id']} ({round(n['future_72h_prob']*100)}% 72h)" for n in at_risk[:4])
        lines.append(f"- **Top At-Risk GPUs (Agent 1):** {top_n}.")
    if racks:
        top_r = ", ".join(f"{r['rack_id']} ({r['fault_class']})" for r in racks[:4])
        lines.append(f"- **Cooling & Power Flags (Agent 2):** {top_r}.")
    if quars:
        top_q = ", ".join(f"{q['node_id']} ({q['status']}, {q['failure_streak']}x)" for q in quars[:4])
        lines.append(f"- **Triage Queue (Agent 3):** {top_q}.")
    a4 = ctx.get("agent4_alert_triage") or {}
    if a4:
        lines.append(
            f"- **Alert Triage (Agent 4):** {a4.get('active_incidents', 0)} active incidents "
            f"({a4.get('critical_incidents', 0)} P1), {a4.get('duplicate_alerts_suppressed', 0)} duplicates suppressed "
            f"({a4.get('noise_reduction_pct', 0)}% noise reduction)."
        )
    if has_key:
        lines.append(
            "\n*(Groq/OpenAI request was temporarily rate-limited or unreachable — showing instant grounded telemetry fallback.)*"
        )
    else:
        lines.append(
            "\n*(Showing deterministic telemetry summary because no Groq or Corporate OpenAI API key is active yet. "
            "Open **AI / LLM Settings** in the top bar to connect Groq or Corporate OpenAI.)*"
        )
    return "\n".join(lines)


@router.get("/llm/config", response_model=LLMConfigResponse)
def get_llm_config_route(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LLMConfigResponse:
    return to_config_response(get_effective_llm_config(db))


@router.put("/llm/config", response_model=LLMConfigResponse)
def update_llm_config_route(
    payload: LLMConfigUpdateRequest,
    _: UserModel = Depends(require_roles("operator", "admin")),
    db: Session = Depends(get_db),
) -> LLMConfigResponse:
    return save_llm_config(db, payload)


@router.post("/llm/reset", response_model=LLMConfigResponse)
def reset_llm_config_route(
    _: UserModel = Depends(require_roles("operator", "admin")),
    db: Session = Depends(get_db),
) -> LLMConfigResponse:
    return reset_llm_config(db)


@router.post("/llm/test", response_model=LLMTestResponse)
async def test_llm_route(
    payload: LLMTestRequest | None = None,
    _: UserModel = Depends(require_roles("operator", "admin")),
    db: Session = Depends(get_db),
) -> LLMTestResponse:
    return await test_llm_connection(db, override=payload)


@router.post("/copilot/ask", response_model=CopilotAskResponse)
async def ask_copilot(
    payload: CopilotAskRequest,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CopilotAskResponse:
    ctx = _build_live_fleet_context(db)
    system_prompt = (
        "You are CoreWeave AI Ops Copilot — a sharp, helpful GPU Data Center assistant for both executives and SREs. "
        "Answer ONLY from the provided live telemetry JSON. Cite exact node IDs, rack IDs, percentages, job IDs, and "
        "maintenance windows when relevant. Keep answers concise, clear, and actionable.\n\n"
        f"LIVE FLEET CONTEXT:\n{json.dumps(ctx, default=str)}"
    )
    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for msg in payload.history[-6:]:
        messages.append({"role": msg.role, "content": msg.content})
    messages.append({"role": "user", "content": payload.question})

    reply, cfg = await llm_chat(messages, temperature=0.2, max_tokens=1400, timeout=18.0, db=db)
    used_llm = reply is not None
    answer = (
        reply
        if reply is not None
        else _offline_copilot_fallback(payload.question, ctx, has_key=bool(cfg.api_key))
    )

    return CopilotAskResponse(
        answer=answer,
        used_llm=used_llm,
        provider=cfg.provider,
        model=cfg.model,
        ssl_bypassed=cfg.bypass_ssl,
        grounded_tick=int(ctx["tick_id"]),
        sim_timestamp_utc=str(ctx["sim_timestamp_utc"]),
    )


@router.post("/reports/executive-brief", response_model=ExecutiveBriefResponse)
async def generate_executive_brief(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExecutiveBriefResponse:
    report = _build_report(db)
    summary_payload = {
        "tick": report.engine_status.current_tick,
        "sim_timestamp_utc": report.engine_status.sim_timestamp_utc,
        "fleet_health_score": report.engine_status.fleet_health_score,
        "healthy_nodes": report.engine_status.healthy_nodes,
        "warning_nodes": report.engine_status.warning_nodes,
        "critical_nodes": report.engine_status.critical_nodes,
        "quarantined_nodes_count": report.engine_status.quarantined_nodes_count,
        "ml_metrics": [
            {"model": m.model_name, "precision": m.precision, "recall": m.recall, "f1": m.f1, "roc_auc": m.roc_auc}
            for m in report.ml_metrics
        ],
        "throttling_impact": report.throttling_impact,
        "energy_efficiency": report.energy_efficiency,
        "cluster_readiness": report.cluster_readiness,
        "top_recent_decisions": [
            {
                "agent": d.agent_name,
                "entity": d.entity_id,
                "severity": d.severity,
                "title": d.plain_title,
                "action": d.what_agent_did_automatically,
            }
            for d in report.recent_decisions[:8]
        ],
    }

    prompt = (
        "Write an executive shift-handoff brief in Markdown with 4 short sections: "
        "1) Fleet Status & Business Impact, 2) Predictive Watchdog & SLA Protection, "
        "3) Cooling & Energy Efficiency, 4) Priority Actions for Next Shift. "
        "Use exact numbers from this report JSON:\n"
        f"{json.dumps(summary_payload, default=str)}"
    )
    reply, cfg = await llm_chat(
        [
            {"role": "system", "content": "You are an executive AI data center operations advisor."},
            {"role": "user", "content": prompt},
        ],
        temperature=0.25,
        max_tokens=1600,
        timeout=18.0,
        db=db,
    )

    if reply is None:
        es = report.engine_status
        ee = report.energy_efficiency
        cr = report.cluster_readiness
        ti = report.throttling_impact
        note = (
            "\n*(Groq/OpenAI request was temporarily rate-limited or unreachable — showing instant deterministic brief.)*"
            if cfg.api_key
            else "\n*(Deterministic brief shown — configure a Groq or Corporate OpenAI key in **AI / LLM Settings** for custom natural-language synthesis.)*"
        )
        reply = "\n".join(
            [
                f"### Executive Fleet Brief (Tick #{es.current_tick} • {es.sim_timestamp_utc})",
                f"- **Fleet Health & Availability:** Overall health is **{es.fleet_health_score}/100** "
                f"({es.healthy_nodes} healthy, {es.warning_nodes} early-warning, {es.critical_nodes} critical; {es.quarantined_nodes_count} quarantined).",
                f"- **Predictive Reliability:** 72-hour failure ensemble achieves **F1 {report.ml_metrics[1].f1:.3f}** "
                f"(ROC-AUC **{report.ml_metrics[1].roc_auc:.3f}**) and automatically books zero-disruption repair windows.",
                f"- **Cooling & Energy Efficiency:** Fleet average is **{ee['fleet_avg_kwh_per_gpu_hr']} kWh/GPU-hr** "
                f"(PUE **{ee['fleet_avg_pue']}**), with **{ti['throttled_pct']}%** historical job throttling.",
                f"- **Cluster Launch Readiness:** Overall bring-up pass rate is **{cr['overall_pass_rate_pct']}%** across {cr['total_runs_evaluated']} evaluated runs.",
                note,
            ]
        )
        used_llm = False
    else:
        used_llm = True

    return ExecutiveBriefResponse(
        brief_markdown=reply,
        used_llm=used_llm,
        provider=cfg.provider,
        model=cfg.model,
        ssl_bypassed=cfg.bypass_ssl,
        generated_at=datetime.now(timezone.utc),
    )


@router.post("/quarantines/{node_id}/ai-review", response_model=QuarantineAIReviewResponse)
async def ai_review_quarantine(
    node_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuarantineAIReviewResponse:
    rec = db.get(QuarantineRecordModel, node_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"No triage/quarantine record for '{node_id}'.")

    engine = get_ops_engine()
    nf_match = next((n for n in engine.latest_nf if n.node_id == node_id), None)
    to_match = next((t for t in engine.latest_to if t.node_id == node_id), None)

    node_ctx = {
        "node_id": rec.node_id,
        "cluster_id": rec.cluster_id,
        "gpu_model": rec.gpu_model,
        "status": rec.status,
        "failure_streak": rec.failure_streak,
        "total_failures": rec.total_failures,
        "reason": rec.reason,
        "latest_watchdog": (
            {
                "severity": nf_match.severity,
                "future_72h_prob": nf_match.future_72h_fault_prob,
                "xid": nf_match.raw_telemetry.get("xid_error_code"),
                "hbm_remapped": nf_match.raw_telemetry.get("hbm_remapped_rows"),
                "pcie_replay": nf_match.raw_telemetry.get("pcie_replay_per_min"),
            }
            if nf_match
            else None
        ),
        "latest_launchpad": (
            {
                "nccl_pct": to_match.nccl_efficiency_pct,
                "ib_pct": to_match.ib_fabric_healthy_pct,
                "sdc_errors": to_match.burn_in_sdc_errors,
                "gate_failures": to_match.gate_failures,
            }
            if to_match
            else None
        ),
    }

    parsed, cfg = await llm_chat_json(
        [
            {
                "role": "system",
                "content": (
                    "You are a GPU Cluster Reliability Engineer. Return JSON with keys: "
                    "'summary' (2 sentences) and 'verification_checklist' (list of 3-4 concrete checks before releasing quarantine)."
                ),
            },
            {"role": "user", "content": json.dumps(node_ctx, default=str)},
        ],
        temperature=0.2,
        max_tokens=1400,
        timeout=15.0,
        db=db,
    )

    if parsed and isinstance(parsed.get("verification_checklist"), list):
        summary = str(parsed.get("summary") or rec.plain_explanation)
        checklist = [str(item) for item in parsed["verification_checklist"][:5]]
        used_llm = True
    else:
        summary = (
            f"{rec.node_id} ({rec.gpu_model}) is currently {rec.status} with a {rec.failure_streak}x streak "
            f"({rec.total_failures} total failures). Cause: {rec.reason}."
        )
        checklist = [
            "Confirm hardware/firmware remediation or optic reseat is logged on the node.",
            "Verify DCGM Level 3/4 diagnostics PASS with zero Xid 48/64/74/79/95 events.",
            "Confirm InfiniBand NDR links are 100.0% healthy and NCCL BusBW >= 92% of target.",
            "Confirm 24h burn-in completes with 0 Silent Data Corruption (SDC) errors before production.",
        ]
        used_llm = False

    return QuarantineAIReviewResponse(
        node_id=rec.node_id,
        summary=summary,
        verification_checklist=checklist,
        used_llm=used_llm,
        provider=cfg.provider,
        model=cfg.model,
        ssl_bypassed=cfg.bypass_ssl,
    )
