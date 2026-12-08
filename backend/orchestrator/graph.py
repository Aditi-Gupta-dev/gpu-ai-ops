"""LangGraph 4-agent supervisor coordinating Watchdog, Guardian, Launchpad, and Alert Triage."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from backend.agents.alert_triage import collect_alerts_from_agents, run_alert_triage_cycle
from backend.agents.node_failure import score_node_failure_batch
from backend.agents.power_thermal import (
    build_all_rack_baselines,
    build_outbox_alerts,
    evaluate_power_thermal_batch,
)
from backend.agents.test_orchestrator import evaluate_test_batch
from backend.core.datasets import DatasetRepository
from backend.core.hitl import propose_hitl_action
from backend.core.models_triage_billing import IncidentModel
from backend.core.revenue import compute_incident_revenue_metrics
from backend.core.schemas import (
    AlertOutboxItem,
    NodeFailureScoreResult,
    PlainEnglishNarrative,
    PowerThermalEvaluationResult,
    RackBaselineSummary,
    TestOrchestrationResult,
)


class SupervisorTickState(TypedDict, total=False):
    tick_id: int
    sim_timestamp_utc: str
    nf_df: Any
    nf_history_df: Any
    pt_df: Any
    to_df: Any
    alert_df: Any
    nf_results: list[NodeFailureScoreResult]
    pt_results: list[PowerThermalEvaluationResult]
    to_results: list[TestOrchestrationResult]
    outbox_alerts: list[AlertOutboxItem]
    live_nf_by_node: dict[str, str]
    live_pt_by_node: dict[str, str]
    correlated_events: list[dict[str, Any]]
    decision_records: list[dict[str, Any]]
    fleet_health_score: float
    triage_summary: dict[str, Any]


def build_supervisor_graph(
    *,
    repo: DatasetRepository,
    rack_baselines: dict[str, RackBaselineSummary],
    db_getter: Any,
):
    """Compile a single LangGraph StateGraph coordinating all 4 autonomous AI operational agents."""

    def ingest_tick_node(state: SupervisorTickState) -> SupervisorTickState:
        tick = int(state["tick_id"])
        ts, nf_df = repo.get_nf_slice(tick)
        nf_history_df = repo.get_nf_history_up_to(tick)
        _, pt_df = repo.get_pt_slice(tick)
        to_df = repo.get_to_slice(tick, batch_size=50)
        alert_df = repo.get_alert_events_slice(tick, batch_size=16)
        return {
            "sim_timestamp_utc": ts,
            "nf_df": nf_df,
            "nf_history_df": nf_history_df,
            "pt_df": pt_df,
            "to_df": to_df,
            "alert_df": alert_df,
        }

    def agent1_watchdog_node(state: SupervisorTickState) -> SupervisorTickState:
        nf_results = score_node_failure_batch(
            current_df=state["nf_df"],
            history_df=state["nf_history_df"],
            repo=repo,
        )
        live_nf_by_node = {r.node_id: r.predicted_realtime_verdict for r in nf_results}
        return {"nf_results": nf_results, "live_nf_by_node": live_nf_by_node}

    def agent2_guardian_node(state: SupervisorTickState) -> SupervisorTickState:
        tick = int(state["tick_id"])
        pt_results = evaluate_power_thermal_batch(
            current_df=state["pt_df"],
            baselines=rack_baselines,
            repo=repo,
        )
        # Map rack/node verdict for Agent 3 cross-agent correlation
        live_pt_by_rack = {r.rack_id: r.predicted_verdict for r in pt_results}
        live_pt_by_node: dict[str, str] = {}
        for node_id, topo in repo.topology_by_node.items():
            rack_id = str(topo["rack_id"])
            if rack_id in live_pt_by_rack:
                live_pt_by_node[node_id] = live_pt_by_rack[rack_id]
        for r in pt_results:
            live_pt_by_node[r.node_id] = r.predicted_verdict
        outbox_alerts = build_outbox_alerts(tick, pt_results)
        return {
            "pt_results": pt_results,
            "live_pt_by_node": live_pt_by_node,
            "outbox_alerts": outbox_alerts,
        }

    def agent3_launchpad_node(state: SupervisorTickState) -> SupervisorTickState:
        db: Session = db_getter()
        to_results = evaluate_test_batch(
            runs_df=state["to_df"],
            db=db,
            repo=repo,
            live_nf_by_node=state.get("live_nf_by_node", {}),
            live_pt_by_node=state.get("live_pt_by_node", {}),
        )
        return {"to_results": to_results}

    def correlator_supervisor_node(state: SupervisorTickState) -> SupervisorTickState:
        tick = int(state["tick_id"])
        ts = str(state["sim_timestamp_utc"])
        nf_results: list[NodeFailureScoreResult] = state.get("nf_results", [])
        pt_results: list[PowerThermalEvaluationResult] = state.get("pt_results", [])
        to_results: list[TestOrchestrationResult] = state.get("to_results", [])

        nf_by_node = {r.node_id: r for r in nf_results}
        pt_by_rack = {r.rack_id: r for r in pt_results}

        decisions: list[dict[str, Any]] = []
        correlated_events: list[dict[str, Any]] = []

        # 1. Record significant Agent 1 events + up to 2 healthy check-ins so story feed stays rich
        nf_flagged = [r for r in nf_results if r.severity in ("CRITICAL", "WARNING")]
        nf_healthy = [r for r in nf_results if r.severity == "OK"]
        for r in nf_flagged[:8] + (nf_healthy[:1] if not nf_flagged else []):
            decisions.append(
                {
                    "tick_id": tick,
                    "sim_timestamp_utc": ts,
                    "agent_name": "node_failure_watchdog",
                    "entity_id": r.node_id,
                    "cluster_id": r.cluster_id,
                    "severity": r.severity,
                    "verdict": r.predicted_realtime_verdict,
                    "plain_title": r.narrative.plain_title,
                    "what_happened": r.narrative.what_happened,
                    "everyday_analogy": r.narrative.everyday_analogy,
                    "why_it_matters": r.narrative.why_it_matters,
                    "what_agent_did_automatically": r.narrative.what_agent_did_automatically,
                    "narrative_verdict": r.narrative.verdict,
                    "technical_payload": {
                        "record_id": r.record_id,
                        "gpu_id": r.gpu_id,
                        "realtime_fault_prob": r.realtime_fault_prob,
                        "future_72h_fault_prob": r.future_72h_fault_prob,
                        "guardrail_reasons": r.guardrail_reasons,
                        "repair_window": r.repair_window.model_dump(),
                    },
                }
            )

        # 2. Record significant Agent 2 events (including Sensor Fault separations!)
        pt_flagged = [r for r in pt_results if r.severity in ("CRITICAL", "SENSOR_FAULT", "WARNING")]
        pt_healthy = [r for r in pt_results if r.severity == "OK"]
        for r in pt_flagged[:6] + (pt_healthy[:1] if not pt_flagged else []):
            decisions.append(
                {
                    "tick_id": tick,
                    "sim_timestamp_utc": ts,
                    "agent_name": "power_thermal_guardian",
                    "entity_id": r.rack_id,
                    "cluster_id": r.cluster_id,
                    "severity": r.severity,
                    "verdict": r.predicted_verdict,
                    "plain_title": r.narrative.plain_title,
                    "what_happened": r.narrative.what_happened,
                    "everyday_analogy": r.narrative.everyday_analogy,
                    "why_it_matters": r.narrative.why_it_matters,
                    "what_agent_did_automatically": r.narrative.what_agent_did_automatically,
                    "narrative_verdict": r.narrative.verdict,
                    "technical_payload": {
                        "record_id": r.record_id,
                        "node_id": r.node_id,
                        "fault_class": r.fault_class,
                        "is_sensor_fault": r.is_sensor_fault,
                        "is_real_thermal_emergency": r.is_real_thermal_emergency,
                        "baseline_source": r.baseline_source,
                        "energy_kwh_per_gpu_hr": r.energy_kwh_per_gpu_hr,
                    },
                }
            )

        # 3. Record Agent 3 cluster gating, retries, and quarantines
        to_flagged = [r for r in to_results if r.predicted_cluster_verdict == "FAIL" or r.auto_retried]
        to_passed = [r for r in to_results if r.predicted_cluster_verdict == "PASS" and not r.auto_retried]
        for r in to_flagged[:6] + to_passed[:1]:
            sev = "CRITICAL" if r.predicted_cluster_verdict == "FAIL" else "OK"
            decisions.append(
                {
                    "tick_id": tick,
                    "sim_timestamp_utc": ts,
                    "agent_name": "test_orchestrator",
                    "entity_id": r.node_id,
                    "cluster_id": r.cluster_id,
                    "severity": sev,
                    "verdict": r.predicted_cluster_verdict,
                    "plain_title": r.narrative.plain_title,
                    "what_happened": r.narrative.what_happened,
                    "everyday_analogy": r.narrative.everyday_analogy,
                    "why_it_matters": r.narrative.why_it_matters,
                    "what_agent_did_automatically": r.narrative.what_agent_did_automatically,
                    "narrative_verdict": r.narrative.verdict,
                    "technical_payload": {
                        "run_id": r.run_id,
                        "nccl_efficiency_pct": r.nccl_efficiency_pct,
                        "ib_fabric_healthy_pct": r.ib_fabric_healthy_pct,
                        "burn_in_sdc_errors": r.burn_in_sdc_errors,
                        "retry_count": r.retry_count,
                        "quarantined_persisted": r.quarantined_persisted,
                        "gate_failures": r.gate_failures,
                    },
                }
            )

        # 4. Cross-Agent Correlation (Supervisor)
        for node_id, nf in nf_by_node.items():
            topo = repo.topology_by_node.get(node_id)
            if not topo:
                continue
            rack_id = str(topo["rack_id"])
            pt = pt_by_rack.get(rack_id)
            if pt and (nf.severity in ("CRITICAL", "WARNING")) and pt.is_real_thermal_emergency:
                corr_narrative = PlainEnglishNarrative(
                    plain_title=f"Double trouble spotted on {node_id} & {rack_id}",
                    what_happened=(
                        f"Watchdog sees {round(nf.future_72h_fault_prob * 100)}% fault risk on {node_id} "
                        f"at the same time Guardian detected '{pt.fault_class}' in {rack_id}."
                    ),
                    everyday_analogy=(
                        "Like a runner getting cramps while the stadium AC breaks — heat makes hardware glitches spiral faster."
                    ),
                    why_it_matters=(
                        "Linking heat spikes with chip errors catches compounding failures before they knock out an entire cluster."
                    ),
                    what_agent_did_automatically=(
                        f"Supervisor linked Watchdog + Guardian alerts, paused Launchpad promotion for {nf.cluster_id}, "
                        f"and scheduled repair during '{nf.repair_window.disruption_risk}'."
                    ),
                    verdict="CRITICAL_BLOCKED",
                )
                correlated_events.append(
                    {"node_id": node_id, "rack_id": rack_id, "cluster_id": nf.cluster_id}
                )
                decisions.append(
                    {
                        "tick_id": tick,
                        "sim_timestamp_utc": ts,
                        "agent_name": "supervisor_correlator",
                        "entity_id": f"{node_id}@{rack_id}",
                        "cluster_id": nf.cluster_id,
                        "severity": "CRITICAL",
                        "verdict": "CORRELATED_HOLD",
                        "plain_title": corr_narrative.plain_title,
                        "what_happened": corr_narrative.what_happened,
                        "everyday_analogy": corr_narrative.everyday_analogy,
                        "why_it_matters": corr_narrative.why_it_matters,
                        "what_agent_did_automatically": corr_narrative.what_agent_did_automatically,
                        "narrative_verdict": corr_narrative.verdict,
                        "technical_payload": {
                            "node_id": node_id,
                            "rack_id": rack_id,
                            "cdu_id": str(topo.get("cdu_id", "")),
                            "ib_leaf_switch_id": str(topo.get("ib_leaf_switch_id", "")),
                            "ib_rail_group": str(topo.get("ib_rail_group", "")),
                            "nf_72h_prob": nf.future_72h_fault_prob,
                            "pt_fault_class": pt.fault_class,
                        },
                    }
                )

        # Compute Fleet Health Score (0-100)
        total_nodes = max(1, len(nf_results))
        crit_nf = sum(1 for r in nf_results if r.severity == "CRITICAL")
        warn_nf = sum(1 for r in nf_results if r.severity == "WARNING")
        crit_pt = sum(1 for r in pt_results if r.is_real_thermal_emergency)
        fail_to = sum(1 for r in to_results if r.predicted_cluster_verdict == "FAIL")
        penalty = (
            (crit_nf / total_nodes) * 45.0
            + (warn_nf / total_nodes) * 15.0
            + (crit_pt / max(1, len(pt_results))) * 25.0
            + (fail_to / max(1, len(to_results))) * 15.0
        )
        fleet_health_score = round(max(5.0, min(100.0, 100.0 - penalty)), 1)

        # Emit HITL-gated proposals for high-risk nodes & real thermal/efficiency racks (never auto-execute)
        db: Session | None = db_getter()
        if db is not None:
            for r in nf_results:
                if r.severity in ("CRITICAL", "WARNING") or r.node_failure_risk_score >= 50.0:
                    propose_hitl_action(
                        db,
                        tick_id=tick,
                        agent_name="node_failure_watchdog",
                        entity_type="node",
                        entity_id=r.node_id,
                        cluster_id=r.cluster_id,
                        action_type="CORDON_AND_DRAIN",
                        severity=r.severity,
                        proposed_payload={
                            "node_id": r.node_id,
                            "gpu_model": r.gpu_model,
                            "recommended_action": r.recommended_action,
                            "active_job_id": r.active_job_id,
                            "repair_window": r.repair_window.model_dump(),
                            "node_failure_risk_score": r.node_failure_risk_score,
                        },
                        estimated_revenue_protected_usd=r.estimated_revenue_at_risk_usd,
                        gpu_hours_saved=r.gpu_hours_at_risk,
                        goodput_preserved_pct=max(5.0, round(100.0 - r.goodput_at_risk_pct, 1)),
                        rationale_summary=(
                            f"Risk {r.node_failure_risk_score:.0f}/100 ({r.recommended_action}) on {r.node_id}; "
                            f"{r.repair_window.plain_explanation}"
                        ),
                    )
            for r in pt_results:
                if (not r.is_sensor_fault) and (r.is_real_thermal_emergency or r.throttling_risk_score >= 45.0):
                    sp = r.recommended_setpoint or {}
                    propose_hitl_action(
                        db,
                        tick_id=tick,
                        agent_name="power_thermal_guardian",
                        entity_type="rack",
                        entity_id=r.rack_id,
                        cluster_id=r.cluster_id,
                        action_type="COOLING_SETPOINT_OVERRIDE",
                        severity=r.severity,
                        proposed_payload={
                            "rack_id": r.rack_id,
                            "cdu_id": r.cdu_id,
                            "pump_speed_delta_pct": sp.get("pump_speed_delta_pct", 20.0),
                            "inlet_temp_trim_c": sp.get("inlet_temp_trim_c", -2.0),
                            "workload_shift_pct": sp.get("workload_shift_pct", 0.0),
                            "summary": sp.get("summary", "Increase cooling flow"),
                            "throttling_risk_score": r.throttling_risk_score,
                        },
                        estimated_revenue_protected_usd=r.estimated_revenue_protected_usd,
                        gpu_hours_saved=round(r.rack_gpu_count * (r.goodput_preserved_pct / 100.0) * 4.0, 2),
                        goodput_preserved_pct=r.goodput_preserved_pct,
                        rationale_summary=(
                            f"Throttling risk {r.throttling_risk_score:.0f}/100 ({r.fault_class}) on {r.rack_id}; "
                            f"proposed: {sp.get('summary', r.recommended_facility_action)}."
                        ),
                    )

        return {
            "correlated_events": correlated_events,
            "decision_records": decisions,
            "fleet_health_score": fleet_health_score,
        }

    def agent4_alert_triage_node(state: SupervisorTickState) -> SupervisorTickState:
        db: Session = db_getter()
        tick = int(state["tick_id"])
        ts = str(state["sim_timestamp_utc"])

        live_agent_alerts = collect_alerts_from_agents(
            tick_id=tick,
            sim_timestamp_utc=ts,
            nf_results=state.get("nf_results", []),
            pt_results=state.get("pt_results", []),
            to_results=state.get("to_results", []),
            repo=repo,
        )
        # Re-emit external telemetry alerts with tick-scoped live timestamps for event-driven correlation replay
        ext_alerts = []
        transient_seen = 0
        alert_df = state.get("alert_df")
        if alert_df is not None and not alert_df.empty:
            for a in alert_df.to_dict(orient="records"):
                is_trans = str(a.get("event_status", "")) == "TRANSIENT_CLEARED"
                if is_trans:
                    if transient_seen >= 3:
                        continue
                    transient_seen += 1
                ext_alerts.append(
                    {
                        **a,
                        "alert_id": "",
                        "event_id": f"EVT-REPLAY-T{tick}-{a['event_id']}",
                        "timestamp": ts,
                    }
                )

        combined_raw = live_agent_alerts + ext_alerts[:10]
        triage_summary = run_alert_triage_cycle(
            tick_id=tick,
            sim_timestamp_utc=ts,
            raw_alerts=combined_raw,
            db=db,
        )
        # Queue HITL containment/failover proposals for open P1/P2 incidents
        open_p12 = (
            db.query(IncidentModel)
            .filter(
                IncidentModel.resolution_status.in_(["OPEN", "IN_PROGRESS"]),
                IncidentModel.incident_severity.in_(["P1", "P2"]),
            )
            .limit(10)
            .all()
        )
        for inc in open_p12:
            rev = compute_incident_revenue_metrics(
                node_id=inc.node_id,
                rack_id=inc.rack_id,
                root_cause_category=inc.root_cause_category,
                incident_severity=inc.incident_severity,
                affected_gpu_count=inc.affected_gpu_count,
                affected_node_count=inc.affected_node_count,
                resolution_status=inc.resolution_status,
                downtime_minutes=inc.downtime_minutes,
                repo=repo,
            )
            propose_hitl_action(
                db,
                tick_id=tick,
                agent_name="alert_triage_agent",
                entity_type="incident",
                entity_id=inc.incident_id,
                cluster_id=inc.cluster_id,
                action_type="QUARANTINE_AND_FAILOVER",
                severity=inc.incident_severity,
                proposed_payload={
                    "incident_id": inc.incident_id,
                    "node_id": inc.node_id,
                    "rack_id": inc.rack_id,
                    "blast_radius_scope": rev["blast_radius_scope"],
                    "runbook_id": inc.runbook_id,
                    "recommended_action": inc.resolution_action,
                    "revenue_burn_usd_per_min": rev["revenue_burn_usd_per_min"],
                },
                estimated_revenue_protected_usd=rev["estimated_revenue_at_risk_usd"],
                gpu_hours_saved=rev["gpu_hours_saved"],
                goodput_preserved_pct=92.0 if inc.incident_severity == "P1" else 96.0,
                rationale_summary=(
                    f"{inc.incident_severity} {rev['blast_radius_scope']} incident ({inc.root_cause_category}) "
                    f"impacting {rev['effective_gpu_count']} active GPUs ({rev['gpu_hours_saved']:.1f} GPU-hrs at risk) on {inc.node_id}/{inc.rack_id}."
                ),
            )
        decisions = list(state.get("decision_records", []))
        decisions.extend(triage_summary.pop("decisions", []))
        return {"triage_summary": triage_summary, "decision_records": decisions}

    graph = StateGraph(SupervisorTickState)
    graph.add_node("ingest_tick", ingest_tick_node)
    graph.add_node("agent1_watchdog", agent1_watchdog_node)
    graph.add_node("agent2_guardian", agent2_guardian_node)
    graph.add_node("agent3_launchpad", agent3_launchpad_node)
    graph.add_node("correlator_supervisor", correlator_supervisor_node)
    graph.add_node("agent4_alert_triage", agent4_alert_triage_node)

    graph.add_edge(START, "ingest_tick")
    graph.add_edge("ingest_tick", "agent1_watchdog")
    graph.add_edge("agent1_watchdog", "agent2_guardian")
    graph.add_edge("agent2_guardian", "agent3_launchpad")
    graph.add_edge("agent3_launchpad", "correlator_supervisor")
    graph.add_edge("correlator_supervisor", "agent4_alert_triage")
    graph.add_edge("agent4_alert_triage", END)

    return graph.compile()
