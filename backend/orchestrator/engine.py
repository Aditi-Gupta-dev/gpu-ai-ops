"""Autonomous background replay engine running the LangGraph multi-agent supervisor."""

from __future__ import annotations

import asyncio
from collections import deque
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from backend.agents.alert_triage import compute_alert_triage_kpis
from backend.agents.power_thermal import build_all_rack_baselines
from backend.core.config import get_settings
from backend.core.database import (
    AlertOutboxModel,
    AutonomousDecisionModel,
    EngineStateModel,
    QuarantineRecordModel,
    SessionLocal,
)
from backend.core.datasets import DatasetRepository, get_dataset_repo
from backend.core.hitl import get_pending_action_map, get_runtime_state_map
from backend.core.lifecycle import get_lifecycle_state_map, overlay_lifecycle_on_node_tile
from backend.core.models_hitl import HITLActionModel
from backend.core.models_triage_billing import IncidentModel
from backend.core.revenue import (
    COLOR_CRITICAL,
    COLOR_HEALTHY,
    COLOR_HIGH_WARNING,
    COLOR_WARNING,
    compute_incident_revenue_metrics,
)
from backend.core.seed_triage_billing import seed_agent4_agent5_tables
from backend.core.llm import get_effective_llm_config
from backend.core.plain_english import maybe_polish_with_llm
from backend.ml.self_learning import maybe_trigger_auto_retrain
from backend.core.schemas import (
    AlertOutboxItem,
    AutonomousDecisionSchema,
    DashboardOverviewResponse,
    EngineStatusResponse,
    HITLActionSchema,
    NodeFailureScoreResult,
    PlainEnglishNarrative,
    PowerThermalEvaluationResult,
    QuarantineRecordSchema,
    RackBaselineSummary,
    TestOrchestrationResult,
)
from backend.ml.train import ensure_models_loaded
from backend.orchestrator.graph import build_supervisor_graph

logger = logging.getLogger(__name__)


class AutonomousOpsEngine:
    """Singleton orchestrator driving continuous autonomous telemetry ingestion & agent decisions."""

    def __init__(self, repo: DatasetRepository | None = None) -> None:
        self.repo = repo or get_dataset_repo()
        self.settings = get_settings()
        self.rack_baselines: dict[str, RackBaselineSummary] = build_all_rack_baselines(
            self.repo.power_thermal_df
        )
        self._task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None
        self._tick_lock = asyncio.Lock()

        self.running: bool = False
        self.paused: bool = False
        self.speed_multiplier: float = float(self.settings.autonomous_speed_multiplier)
        self.tick_interval_sec: float = float(self.settings.autonomous_tick_interval_sec)
        self.current_tick: int = 0
        self.sim_timestamp_utc: str = self.repo.nf_timestamps[0]
        self.fleet_health_score: float = 100.0
        self.last_tick_duration_ms: float = 0.0

        self.latest_nf: list[NodeFailureScoreResult] = []
        self.latest_pt: list[PowerThermalEvaluationResult] = []
        self.latest_to: list[TestOrchestrationResult] = []
        self.latest_correlated: list[dict[str, Any]] = []
        self._goodput_history: deque[dict[str, Any]] = deque(maxlen=30)

        self._subscribers: set[asyncio.Queue[str]] = set()
        self._active_db: Session | None = None
        self._last_bg_llm_at: float = 0.0
        self._bg_llm_cooldown_until: float = 0.0
        self._graph = build_supervisor_graph(
            repo=self.repo,
            rack_baselines=self.rack_baselines,
            db_getter=lambda: self._active_db,
        )

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subscribers.discard(q)

    def _broadcast(self, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, default=str)
        dead: list[asyncio.Queue[str]] = []
        for q in list(self._subscribers):
            try:
                if q.full():
                    q.get_nowait()
                q.put_nowait(encoded)
            except Exception:
                dead.append(q)
        for q in dead:
            self._subscribers.discard(q)

    def _restore_or_init_state(self, db: Session) -> None:
        seed_agent4_agent5_tables(db, self.repo)
        state_row = db.get(EngineStateModel, 1)
        if state_row is None:
            state_row = EngineStateModel(
                id=1,
                current_tick=0,
                paused=False,
                speed_multiplier=self.speed_multiplier,
                sim_timestamp_utc=self.repo.nf_timestamps[0],
                fleet_health_score=100.0,
            )
            db.add(state_row)
            db.commit()
        else:
            self.current_tick = int(state_row.current_tick)
            self.paused = bool(state_row.paused)
            self.speed_multiplier = float(state_row.speed_multiplier or 1.0)
            self.sim_timestamp_utc = state_row.sim_timestamp_utc or self.repo.nf_timestamps[0]
            self.fleet_health_score = float(state_row.fleet_health_score or 100.0)

    def _run_tick_sync(self, tick_to_run: int) -> dict[str, Any]:
        started = time.perf_counter()
        db = SessionLocal()
        self._active_db = db
        try:
            out = self._graph.invoke({"tick_id": tick_to_run})

            nf_results: list[NodeFailureScoreResult] = out["nf_results"]
            pt_results: list[PowerThermalEvaluationResult] = out["pt_results"]
            to_results: list[TestOrchestrationResult] = out["to_results"]
            outbox_items = out.get("outbox_alerts", [])
            decision_records = out.get("decision_records", [])
            fleet_score = float(out.get("fleet_health_score", 100.0))
            sim_ts = str(out["sim_timestamp_utc"])

            inserted_decisions: list[AutonomousDecisionModel] = []
            for dec in decision_records:
                row_obj = AutonomousDecisionModel(**dec)
                db.add(row_obj)
                inserted_decisions.append(row_obj)

            for alert in outbox_items:
                db.add(
                    AlertOutboxModel(
                        tick_id=alert.tick_id,
                        timestamp_utc=alert.timestamp_utc,
                        channel=alert.channel,
                        target=alert.target,
                        severity=alert.severity,
                        rack_id=alert.rack_id,
                        node_id=alert.node_id,
                        fault_classification=alert.fault_classification,
                        plain_summary=alert.plain_summary,
                        payload_json=alert.payload_json,
                        status=alert.status,
                    )
                )

            # Prune very old decision/outbox rows beyond 2500 to keep SQLite responsive
            total_dec = db.query(AutonomousDecisionModel).count()
            if total_dec > 2500:
                cutoff_id = (
                    db.query(AutonomousDecisionModel.id)
                    .order_by(desc(AutonomousDecisionModel.id))
                    .offset(2000)
                    .limit(1)
                    .scalar()
                )
                if cutoff_id:
                    db.query(AutonomousDecisionModel).filter(
                        AutonomousDecisionModel.id < cutoff_id
                    ).delete(synchronize_session=False)

            state_row = db.get(EngineStateModel, 1)
            if state_row is None:
                state_row = EngineStateModel(id=1)
                db.add(state_row)
            state_row.current_tick = tick_to_run
            state_row.paused = self.paused
            state_row.speed_multiplier = self.speed_multiplier
            state_row.sim_timestamp_utc = sim_ts
            state_row.fleet_health_score = fleet_score
            state_row.updated_at = datetime.now(timezone.utc)

            db.commit()
            maybe_trigger_auto_retrain(db, db_factory=SessionLocal, trigger_reason="AUTO_FEEDBACK_THRESHOLD")
            flagged_ids = [
                row_obj.id
                for row_obj in inserted_decisions
                if row_obj.severity in ("CRITICAL", "SENSOR_FAULT")
            ][:1]

            duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
            self.current_tick = tick_to_run
            self.sim_timestamp_utc = sim_ts
            self.fleet_health_score = fleet_score
            self.last_tick_duration_ms = duration_ms
            self.latest_nf = nf_results
            self.latest_pt = pt_results
            self.latest_to = to_results
            self.latest_correlated = out.get("correlated_events", [])

            return {
                "tick_id": tick_to_run,
                "sim_timestamp_utc": sim_ts,
                "fleet_health_score": fleet_score,
                "duration_ms": duration_ms,
                "decisions_logged": len(decision_records),
                "alerts_emitted": len(outbox_items),
                "flagged_decision_ids": flagged_ids,
            }
        finally:
            self._active_db = None
            db.close()

    async def _enrich_flagged_decisions_with_llm(self, decision_ids: list[int]) -> None:
        if not decision_ids:
            return
        now = time.monotonic()
        if now < self._bg_llm_cooldown_until or (now - self._last_bg_llm_at) < 300.0:
            return
        db = SessionLocal()
        try:
            cfg = get_effective_llm_config(db)
            if not cfg.api_key:
                return
            self._last_bg_llm_at = now
            rows = (
                db.query(AutonomousDecisionModel)
                .filter(AutonomousDecisionModel.id.in_(decision_ids))
                .all()
            )
            for row in rows:
                base_narrative = PlainEnglishNarrative(
                    plain_title=row.plain_title,
                    what_happened=row.what_happened,
                    everyday_analogy=row.everyday_analogy,
                    why_it_matters=row.why_it_matters,
                    what_agent_did_automatically=row.what_agent_did_automatically,
                    verdict=row.narrative_verdict,  # type: ignore[arg-type]
                )
                cache_key = f"{row.agent_name}:{row.entity_id}:{row.verdict}:{row.plain_title}"
                polished = await maybe_polish_with_llm(
                    base_narrative,
                    cache_key=cache_key,
                    context_json=json.dumps(row.technical_payload, default=str),
                    db=db,
                )
                if polished is base_narrative:
                    self._bg_llm_cooldown_until = time.monotonic() + 120.0
                row.plain_title = polished.plain_title
                row.what_happened = polished.what_happened
                row.everyday_analogy = polished.everyday_analogy
                row.why_it_matters = polished.why_it_matters
                row.what_agent_did_automatically = polished.what_agent_did_automatically
            db.commit()
        except Exception as exc:
            logger.debug("Async LLM narrative enrichment skipped: %s", exc)
        finally:
            db.close()

    async def step_once(self, advance: bool = True) -> dict[str, Any]:
        """Run one supervisor tick safely under async lock and broadcast to subscribers."""
        async with self._tick_lock:
            target_tick = (self.current_tick + 1) % self.repo.max_ticks if advance else self.current_tick
            summary = await asyncio.to_thread(self._run_tick_sync, target_tick)
            flagged_ids = summary.pop("flagged_decision_ids", [])
            if flagged_ids:
                asyncio.create_task(self._enrich_flagged_decisions_with_llm(flagged_ids))

            db = SessionLocal()
            try:
                overview = self.build_dashboard_overview(db)
            finally:
                db.close()

            self._broadcast(
                {
                    "event": "tick_update",
                    "summary": summary,
                    "overview": overview.model_dump(mode="json"),
                }
            )
            return summary

    def broadcast_live_snapshot(self) -> None:
        """Push an immediate overview snapshot to WebSocket/SSE clients after HITL state changes."""
        db = SessionLocal()
        try:
            overview = self.build_dashboard_overview(db)
        finally:
            db.close()
        self._broadcast(
            {
                "event": "hitl_update",
                "overview": overview.model_dump(mode="json"),
            }
        )

    async def _loop(self) -> None:
        assert self._stop_event is not None
        logger.info(
            "AutonomousOpsEngine background loop started (interval=%.2fs, speed=%.2fx)",
            self.tick_interval_sec,
            self.speed_multiplier,
        )
        while not self._stop_event.is_set():
            sleep_sec = max(0.4, self.tick_interval_sec / max(0.25, self.speed_multiplier))
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_sec)
                break
            except asyncio.TimeoutError:
                pass

            if self.paused:
                continue
            try:
                await self.step_once(advance=True)
            except Exception as exc:
                logger.exception("Error during autonomous supervisor tick: %s", exc)

    async def start(self) -> None:
        """Initialize models, run initial tick immediately, and start autonomous loop."""
        ensure_models_loaded()
        db = SessionLocal()
        try:
            self._restore_or_init_state(db)
        finally:
            db.close()

        # Run initial tick immediately on boot so UI has live data without waiting
        await self.step_once(advance=False)

        if self.settings.autonomous_boot_enabled and (self._task is None or self._task.done()):
            self.running = True
            self._stop_event = asyncio.Event()
            self._task = asyncio.create_task(self._loop(), name="autonomous_ops_loop")

    async def stop(self) -> None:
        """Gracefully stop background loop."""
        self.running = False
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except asyncio.TimeoutError:
                self._task.cancel()
            self._task = None

    def set_control(
        self,
        action: str,
        speed_multiplier: float | None = None,
    ) -> EngineStatusResponse:
        """Apply Pause / Resume / Speed / Reset controls and persist state."""
        if action == "pause":
            self.paused = True
        elif action == "resume":
            self.paused = False
        elif action == "set_speed" and speed_multiplier is not None:
            self.speed_multiplier = float(speed_multiplier)
        elif action == "reset_replay":
            self.current_tick = 0

        db = SessionLocal()
        try:
            state_row = db.get(EngineStateModel, 1)
            if state_row is not None:
                state_row.paused = self.paused
                state_row.speed_multiplier = self.speed_multiplier
                state_row.current_tick = self.current_tick
                db.commit()
            return self.get_status(db)
        finally:
            db.close()

    def get_status(self, db: Session) -> EngineStatusResponse:
        healthy = sum(1 for r in self.latest_nf if r.severity == "OK")
        warning = sum(1 for r in self.latest_nf if r.severity == "WARNING")
        critical = sum(1 for r in self.latest_nf if r.severity == "CRITICAL")
        quarantined_cnt = (
            db.query(QuarantineRecordModel)
            .filter(QuarantineRecordModel.status == "QUARANTINED")
            .count()
        )
        held_cnt = (
            db.query(QuarantineRecordModel)
            .filter(QuarantineRecordModel.status == "CLUSTER_HELD")
            .count()
        )
        alerts_cnt = db.query(AlertOutboxModel).count()
        return EngineStatusResponse(
            running=self.running,
            paused=self.paused,
            speed_multiplier=self.speed_multiplier,
            tick_interval_sec=self.tick_interval_sec,
            current_tick=self.current_tick,
            max_ticks=self.repo.max_ticks,
            sim_timestamp_utc=self.sim_timestamp_utc,
            fleet_health_score=self.fleet_health_score,
            total_nodes=len(self.latest_nf) or 50,
            healthy_nodes=healthy,
            warning_nodes=warning,
            critical_nodes=critical,
            quarantined_nodes_count=quarantined_cnt,
            cluster_held_nodes_count=held_cnt,
            active_alerts_count=alerts_cnt,
            last_tick_duration_ms=self.last_tick_duration_ms,
        )

    def build_dashboard_overview(self, db: Session) -> DashboardOverviewResponse:
        status_obj = self.get_status(db)
        runtime_states = get_runtime_state_map(db)
        pending_actions = get_pending_action_map(db)
        lifecycle_map = get_lifecycle_state_map(db)

        quarantine_rows = (
            db.query(QuarantineRecordModel)
            .filter(QuarantineRecordModel.status.in_(["QUARANTINED", "CLUSTER_HELD"]))
            .order_by(desc(QuarantineRecordModel.last_updated_at))
            .all()
        )
        quarantine_map = {q.node_id: q for q in quarantine_rows}

        node_heatmap: list[dict[str, Any]] = []
        total_node_rev_risk = 0.0
        for r in self.latest_nf:
            topo = self.repo.topology_by_node.get(r.node_id, {})
            q = quarantine_map.get(r.node_id)
            rt = runtime_states.get(r.node_id)
            pend = pending_actions.get(r.node_id)

            lock_state = "NONE"
            if rt is not None and rt.lock_state != "NONE":
                lock_state = rt.lock_state
            elif q is not None:
                lock_state = q.status
            elif pend is not None:
                lock_state = "PENDING_HITL"

            if lock_state in ("CORDONED_DRAINED", "FAILOVER_CONTAINED"):
                eff_risk = 8.0
                eff_rev_risk = 0.0
                eff_tier = "HEALTHY"
                eff_hex = COLOR_HEALTHY
                color = "green"
            else:
                eff_risk = r.node_failure_risk_score
                eff_rev_risk = r.estimated_revenue_at_risk_usd
                eff_tier = r.severity_tier
                eff_hex = r.tile_hex
                color = (
                    "red"
                    if (r.severity == "CRITICAL" or (q and q.status == "QUARANTINED"))
                    else ("amber" if (r.severity == "WARNING" or (q and q.status == "CLUSTER_HELD")) else "green")
                )

            total_node_rev_risk += eff_rev_risk
            tile_obj: dict[str, Any] = {
                "node_id": r.node_id,
                "short_id": r.node_id.replace("cw-node-", "N"),
                "cluster_id": r.cluster_id,
                "rack_id": topo.get("rack_id", "unknown"),
                "gpu_model": r.gpu_model,
                "severity": r.severity,
                "color": color,
                "severity_tier": eff_tier,
                "tile_hex": eff_hex,
                "future_72h_prob": r.future_72h_fault_prob,
                "node_failure_risk_score": eff_risk,
                "ecc_xid_error_rate": r.ecc_xid_error_rate,
                "nvlink_fabric_health_pct": r.nvlink_fabric_health_pct,
                "clock_throttling_pct": r.clock_throttling_pct,
                "xid_error_code": r.raw_telemetry.get("xid_error_code", 0),
                "hbm_remapped_rows": r.raw_telemetry.get("hbm_remapped_rows", 0),
                "pcie_replay_per_min": r.raw_telemetry.get("pcie_replay_per_min", 0.0),
                "ib_port_rate_gbps": r.raw_telemetry.get("ib_port_rate_gbps", 400),
                "active_job_id": r.active_job_id,
                "active_gpu_count": r.active_gpu_count,
                "estimated_revenue_at_risk_usd": eff_rev_risk,
                "gpu_hours_at_risk": 0.0 if eff_rev_risk == 0 else r.gpu_hours_at_risk,
                "quarantine_status": q.status if q else "NONE",
                "hitl_lock_state": lock_state,
                "pending_hitl_action_id": pend.action_id if pend else (rt.active_hitl_action_id if rt else None),
                "plain_status": (
                    f"Safely drained & cordoned ({lock_state})"
                    if lock_state == "CORDONED_DRAINED"
                    else r.narrative.plain_title
                ),
            }
            lc = lifecycle_map.get(r.node_id)
            if lc is not None:
                lc_overlay = overlay_lifecycle_on_node_tile(lc)
                total_node_rev_risk = total_node_rev_risk - eff_rev_risk + float(lc_overlay.get("estimated_revenue_at_risk_usd", eff_rev_risk))
                tile_obj.update(lc_overlay)
            node_heatmap.append(tile_obj)

        rack_heatmap: list[dict[str, Any]] = []
        total_power_savings_kw = 0.0
        total_cooling_rev_protected = 0.0
        for r in self.latest_pt:
            rt = runtime_states.get(r.rack_id)
            pend = pending_actions.get(r.rack_id)
            lock_state = rt.lock_state if (rt is not None and rt.lock_state != "NONE") else ("PENDING_HITL" if pend else "NONE")

            raw_peak_temp = max(
                float(r.raw_telemetry.get("gpu_core_temp_c", 0.0)),
                float(r.raw_telemetry.get("hbm_memory_temp_c", 0.0)),
            )
            if lock_state in ("COOLING_ADJUSTED", "FAILOVER_CONTAINED"):
                eff_throttle = round(max(10.0, r.throttling_risk_score - 55.0), 1)
                eff_temp = round(max(56.0, raw_peak_temp - 5.0), 1)
                eff_tier = "HEALTHY"
                eff_hex = COLOR_HEALTHY
                color = "green"
            else:
                eff_throttle = r.throttling_risk_score
                eff_temp = round(raw_peak_temp, 1)
                eff_tier = r.severity_tier
                eff_hex = r.tile_hex
                if r.is_sensor_fault:
                    color = "amber"
                elif r.is_real_thermal_emergency:
                    color = "red"
                elif r.severity == "WARNING":
                    color = "amber"
                else:
                    color = "green"

            total_power_savings_kw += r.projected_power_savings_kw
            total_cooling_rev_protected += r.estimated_revenue_protected_usd
            rack_heatmap.append(
                {
                    "rack_id": r.rack_id,
                    "short_id": r.rack_id.replace("rack-", "R"),
                    "cluster_id": r.cluster_id,
                    "cdu_id": r.cdu_id,
                    "cooling_architecture": r.cooling_architecture,
                    "severity": r.severity,
                    "color": color,
                    "severity_tier": eff_tier,
                    "tile_hex": eff_hex,
                    "is_sensor_fault": r.is_sensor_fault,
                    "peak_temp_c": eff_temp,
                    "hbm_memory_temp_c": r.raw_telemetry.get("hbm_memory_temp_c", 0.0),
                    "gpu_core_temp_c": r.raw_telemetry.get("gpu_core_temp_c", 0.0),
                    "thermal_margin_tlimit_c": r.raw_telemetry.get("thermal_margin_tlimit_c", 0.0),
                    "cdu_flow_rate_lpm": r.raw_telemetry.get("cdu_flow_rate_lpm", 0.0),
                    "rack_power_draw_kw": r.raw_telemetry.get("rack_power_draw_kw", 0.0),
                    "rack_power_cap_kw": r.raw_telemetry.get("rack_power_cap_kw", 0.0),
                    "facility_pue": r.facility_pue,
                    "throttling_risk_score": eff_throttle,
                    "cooling_efficiency_pct": r.cooling_efficiency_pct,
                    "projected_power_savings_kw": r.projected_power_savings_kw,
                    "goodput_preserved_pct": r.goodput_preserved_pct,
                    "estimated_revenue_protected_usd": r.estimated_revenue_protected_usd,
                    "recommended_setpoint": r.recommended_setpoint,
                    "active_gpu_count": r.active_gpu_count,
                    "hitl_lock_state": lock_state,
                    "pending_hitl_action_id": pend.action_id if pend else (rt.active_hitl_action_id if rt else None),
                    "plain_status": (
                        f"Cooling override active ({rt.notes})"
                        if lock_state == "COOLING_ADJUSTED" and rt
                        else r.narrative.plain_title
                    ),
                }
            )

        # Build Autonomous Incident Blast-Radius Heatmaps (Rack view + Node view)
        open_incidents = (
            db.query(IncidentModel)
            .filter(IncidentModel.resolution_status.in_(["OPEN", "IN_PROGRESS"]))
            .order_by(desc(IncidentModel.first_detected_at))
            .limit(100)
            .all()
        )
        sev_order = {"P1": 4, "P2": 3, "P3": 2, "P4": 1, "OK": 0}
        inc_by_rack: dict[str, IncidentModel] = {}
        inc_by_node: dict[str, IncidentModel] = {}
        for inc in open_incidents:
            prev_r = inc_by_rack.get(inc.rack_id)
            if prev_r is None or sev_order.get(inc.incident_severity, 0) > sev_order.get(prev_r.incident_severity, 0):
                inc_by_rack[inc.rack_id] = inc
            prev_n = inc_by_node.get(inc.node_id)
            if prev_n is None or sev_order.get(inc.incident_severity, 0) > sev_order.get(prev_n.incident_severity, 0):
                inc_by_node[inc.node_id] = inc

        def _build_inc_tile(entity_id: str, short_id: str, cluster_id: str, inc: IncidentModel | None, gpu_cnt: int) -> dict[str, Any]:
            rt = runtime_states.get(entity_id)
            pend = pending_actions.get(inc.incident_id) if inc else pending_actions.get(entity_id)
            if inc is None:
                return {
                    "entity_id": entity_id,
                    "short_id": short_id,
                    "cluster_id": cluster_id,
                    "incident_id": None,
                    "incident_severity": "OK",
                    "blast_radius_scope": "NONE",
                    "revenue_burn_usd_per_min": 0.0,
                    "estimated_revenue_at_risk_usd": 0.0,
                    "gpu_hours_saved": 0.0,
                    "mttr_minutes": 0,
                    "containment_status": "NOMINAL",
                    "active_gpu_count": gpu_cnt,
                    "hitl_lock_state": rt.lock_state if rt else "NONE",
                    "pending_hitl_action_id": None,
                    "severity_tier": "HEALTHY",
                    "tile_hex": COLOR_HEALTHY,
                    "plain_status": "No active incidents",
                }
            lock_state = rt.lock_state if (rt is not None and rt.lock_state != "NONE") else ("PENDING_HITL" if pend else "NONE")
            contained = lock_state in ("FAILOVER_CONTAINED", "CORDONED_DRAINED")
            rev = compute_incident_revenue_metrics(
                node_id=inc.node_id,
                rack_id=inc.rack_id,
                root_cause_category=inc.root_cause_category,
                incident_severity=inc.incident_severity,
                affected_gpu_count=inc.affected_gpu_count,
                affected_node_count=inc.affected_node_count,
                resolution_status=inc.resolution_status,
                downtime_minutes=inc.downtime_minutes,
                repo=self.repo,
                is_contained=contained,
            )
            return {
                "entity_id": entity_id,
                "short_id": short_id,
                "cluster_id": inc.cluster_id,
                "incident_id": inc.incident_id,
                "incident_severity": "OK" if contained else inc.incident_severity,
                "blast_radius_scope": rev["blast_radius_scope"],
                "revenue_burn_usd_per_min": rev["revenue_burn_usd_per_min"],
                "estimated_revenue_at_risk_usd": 0.0 if contained else rev["estimated_revenue_at_risk_usd"],
                "gpu_hours_saved": rev["gpu_hours_saved"],
                "mttr_minutes": max(6, int(inc.downtime_minutes or 8)),
                "containment_status": "CONTAINED" if contained else ("PENDING_HITL" if pend else "ACTIVE"),
                "active_gpu_count": rev["effective_gpu_count"],
                "hitl_lock_state": lock_state,
                "pending_hitl_action_id": pend.action_id if pend else None,
                "severity_tier": rev["severity_tier"],
                "tile_hex": rev["tile_hex"],
                "plain_status": inc.root_cause_description,
            }

        incident_heatmap = [
            _build_inc_tile(
                r.rack_id,
                r.rack_id.replace("rack-", "R"),
                r.cluster_id,
                inc_by_rack.get(r.rack_id),
                r.rack_gpu_count,
            )
            for r in self.latest_pt
        ]
        incident_node_heatmap = [
            _build_inc_tile(
                n.node_id,
                n.node_id.replace("cw-node-", "N"),
                n.cluster_id,
                inc_by_node.get(n.node_id),
                n.active_gpu_count or n.node_gpu_count,
            )
            for n in self.latest_nf
        ]

        pending_hitl_rows = (
            db.query(HITLActionModel)
            .filter(HITLActionModel.status == "PENDING")
            .order_by(desc(HITLActionModel.estimated_revenue_protected_usd), desc(HITLActionModel.requested_at))
            .limit(30)
            .all()
        )
        executed_rev_protected = (
            db.query(func.coalesce(func.sum(HITLActionModel.estimated_revenue_protected_usd), 0.0))
            .filter(HITLActionModel.status == "EXECUTED")
            .scalar()
            or 0.0
        )

        dec_rows = (
            db.query(AutonomousDecisionModel)
            .filter(AutonomousDecisionModel.agent_name != "usage_billing_validator")
            .order_by(desc(AutonomousDecisionModel.id))
            .limit(25)
            .all()
        )
        alert_rows = (
            db.query(AlertOutboxModel)
            .order_by(desc(AlertOutboxModel.id))
            .limit(15)
            .all()
        )

        to_pass = sum(1 for t in self.latest_to if t.predicted_cluster_verdict == "PASS")
        to_total = max(1, len(self.latest_to))
        avg_energy = (
            round(sum(p.energy_kwh_per_gpu_hr for p in self.latest_pt) / len(self.latest_pt), 3)
            if self.latest_pt
            else 0.0
        )
        avg_cooling_eff = (
            round(sum(p.cooling_efficiency_pct for p in self.latest_pt) / len(self.latest_pt), 1)
            if self.latest_pt
            else 95.0
        )
        throttled_jobs = sum(1 for p in self.latest_pt if p.job_throttled_flag == "YES")
        sensor_faults = sum(1 for p in self.latest_pt if p.is_sensor_fault)
        triage_kpis = compute_alert_triage_kpis(db, repo=self.repo)

        resolved_lifecycle_rev = sum(
            lc.estimated_revenue_protected_usd
            for lc in lifecycle_map.values()
            if lc.stage == "RESOLVED"
        )
        resolved_lifecycle_hrs = sum(
            lc.gpu_hours_saved
            for lc in lifecycle_map.values()
            if lc.stage == "RESOLVED"
        )

        # Compute live per-cluster Goodput vs Throughput comparison from Agents 1, 2 & 3 telemetry
        cluster_ids = sorted(
            {n.cluster_id for n in self.latest_nf}
            | {p.cluster_id for p in self.latest_pt}
            | {t.cluster_id for t in self.latest_to}
        )
        goodput_throughput_comparison: list[dict[str, Any]] = []
        for cid in cluster_ids:
            nf_c = [n for n in self.latest_nf if n.cluster_id == cid]
            pt_c = [p for p in self.latest_pt if p.cluster_id == cid]
            to_c = [t for t in self.latest_to if t.cluster_id == cid]

            avg_throttle = (
                sum(n.clock_throttling_pct for n in nf_c) / len(nf_c) if nf_c else 0.0
            )
            avg_nvlink = (
                sum(n.nvlink_fabric_health_pct for n in nf_c) / len(nf_c) if nf_c else 100.0
            )
            eff_goodput_loss_vals = []
            for n in nf_c:
                rt = runtime_states.get(n.node_id)
                lc = lifecycle_map.get(n.node_id)
                is_resolved_or_contained = (
                    (lc is not None and lc.stage == "RESOLVED")
                    or (rt is not None and rt.lock_state in ("CORDONED_DRAINED", "FAILOVER_CONTAINED"))
                )
                eff_goodput_loss_vals.append(0.0 if is_resolved_or_contained else n.goodput_at_risk_pct)
            avg_rollback_loss = (
                sum(eff_goodput_loss_vals) / len(eff_goodput_loss_vals)
                if eff_goodput_loss_vals
                else 0.0
            )

            avg_thermal_loss = (
                sum(
                    0.0
                    if p.is_sensor_fault
                    else (
                        max(0.0, min(28.0, (p.throttling_risk_score - 25.0) * 0.30))
                        if (p.job_throttled_flag == "YES" or p.throttling_risk_score >= 45.0)
                        else 0.0
                    )
                    for p in pt_c
                )
                / len(pt_c)
                if pt_c
                else 0.0
            )
            avg_nccl_eff = (
                min(100.0, sum(t.nccl_efficiency_pct for t in to_c) / len(to_c))
                if to_c
                else avg_nvlink
            )
            avg_busbw = (
                sum(t.nccl_allreduce_busbw_gbps for t in to_c) / len(to_c) if to_c else 0.0
            )
            target_busbw = (
                sum(t.nccl_target_busbw_gbps for t in to_c) / len(to_c) if to_c else 450.0
            )

            throughput_pct = round(
                max(0.0, min(100.0, avg_nccl_eff * (1.0 - avg_throttle / 100.0))),
                1,
            )
            goodput_pct = round(
                max(
                    0.0,
                    min(
                        throughput_pct,
                        throughput_pct
                        * max(0.0, 1.0 - avg_thermal_loss / 100.0)
                        * max(0.0, 1.0 - avg_rollback_loss / 100.0),
                    ),
                ),
                1,
            )
            top_straggler_node = None
            top_straggler_reason = ""
            if nf_c:
                # Pick highest uncontained rollback/risk node in cluster as top straggler
                ranked_nodes = sorted(
                    nf_c,
                    key=lambda n: (
                        0.0
                        if (
                            (lifecycle_map.get(n.node_id) is not None and lifecycle_map[n.node_id].stage == "RESOLVED")
                            or (
                                runtime_states.get(n.node_id) is not None
                                and runtime_states[n.node_id].lock_state in ("CORDONED_DRAINED", "FAILOVER_CONTAINED")
                            )
                        )
                        else (n.goodput_at_risk_pct + n.node_failure_risk_score * 0.25)
                    ),
                    reverse=True,
                )
                cand = ranked_nodes[0]
                if cand.severity != "OK" or cand.goodput_at_risk_pct >= 5.0:
                    top_straggler_node = cand.node_id
                    top_straggler_reason = f"{cand.node_id} ({cand.goodput_at_risk_pct:.0f}% risk)"
            if top_straggler_node is None and pt_c:
                throttled_racks = [p for p in pt_c if p.job_throttled_flag == "YES" and not p.is_sensor_fault]
                if throttled_racks:
                    worst_r = max(throttled_racks, key=lambda p: p.throttling_risk_score)
                    top_straggler_node = worst_r.node_id
                    top_straggler_reason = f"{worst_r.rack_id} throttled"

            goodput_throughput_comparison.append(
                {
                    "cluster_id": cid,
                    "throughput_pct": throughput_pct,
                    "goodput_pct": goodput_pct,
                    "efficiency_gap_pct": round(max(0.0, throughput_pct - goodput_pct), 1),
                    "nccl_busbw_gbps": round(avg_busbw, 1),
                    "target_busbw_gbps": round(target_busbw, 1),
                    "throttled_racks": sum(1 for p in pt_c if p.job_throttled_flag == "YES"),
                    "at_risk_nodes": sum(1 for n in nf_c if n.severity != "OK"),
                    "top_straggler_node": top_straggler_node,
                    "top_straggler_reason": top_straggler_reason,
                }
            )

        if goodput_throughput_comparison:
            fleet_t = round(
                sum(c["throughput_pct"] for c in goodput_throughput_comparison) / len(goodput_throughput_comparison),
                1,
            )
            fleet_g = round(
                sum(c["goodput_pct"] for c in goodput_throughput_comparison) / len(goodput_throughput_comparison),
                1,
            )
            hist_point = {
                "tick_id": status_obj.current_tick,
                "label": f"T{status_obj.current_tick}",
                "throughput_pct": fleet_t,
                "goodput_pct": fleet_g,
                "waste_gap_pct": round(max(0.0, fleet_t - fleet_g), 1),
            }
            if self._goodput_history and self._goodput_history[-1]["tick_id"] == status_obj.current_tick:
                self._goodput_history[-1] = hist_point
            else:
                self._goodput_history.append(hist_point)

        return DashboardOverviewResponse(
            engine=status_obj,
            cluster_health_score=status_obj.fleet_health_score,
            rack_heatmap=rack_heatmap,
            node_heatmap=node_heatmap,
            incident_heatmap=incident_heatmap,
            incident_node_heatmap=incident_node_heatmap,
            pending_hitl_actions=[HITLActionSchema.model_validate(h).model_dump(mode="json") for h in pending_hitl_rows],
            recent_decisions=[AutonomousDecisionSchema.model_validate(d) for d in dec_rows],
            active_quarantines=[QuarantineRecordSchema.model_validate(q) for q in quarantine_rows],
            recent_alerts=[AlertOutboxItem.model_validate(a) for a in alert_rows],
            goodput_throughput_comparison=goodput_throughput_comparison,
            goodput_throughput_history=list(self._goodput_history),
            kpi_summary={
                "bringup_pass_rate_pct": round((to_pass / to_total) * 100.0, 1),
                "avg_energy_kwh_per_gpu_hr": avg_energy,
                "avg_cooling_efficiency_pct": avg_cooling_eff,
                "total_power_savings_kw": round(total_power_savings_kw, 2),
                "throttled_jobs_active": throttled_jobs,
                "sensor_faults_isolated": sensor_faults,
                "at_risk_72h_nodes": sum(
                    1 for n in self.latest_nf if n.predicted_failure_within_72h == 1
                ),
                "active_incidents": triage_kpis.active_incidents,
                "critical_incidents": triage_kpis.critical_incidents,
                "noise_reduction_pct": triage_kpis.noise_reduction_pct,
                "duplicate_alerts_suppressed": triage_kpis.duplicate_alerts_suppressed,
                "total_revenue_at_risk_usd": round(total_node_rev_risk + triage_kpis.total_revenue_at_risk_usd, 2),
                "total_revenue_protected_usd": round(
                    float(executed_rev_protected) + total_cooling_rev_protected + float(resolved_lifecycle_rev),
                    2,
                ),
                "live_revenue_burn_usd_per_min": triage_kpis.live_revenue_burn_usd_per_min,
                "total_gpu_hours_saved": round(float(triage_kpis.total_gpu_hours_saved) + float(resolved_lifecycle_hrs), 1),
                "pending_hitl_count": len(pending_hitl_rows),
            },
        )


_ENGINE_INSTANCE: AutonomousOpsEngine | None = None


def get_ops_engine() -> AutonomousOpsEngine:
    """Return singleton AutonomousOpsEngine instance."""
    global _ENGINE_INSTANCE
    if _ENGINE_INSTANCE is None:
        _ENGINE_INSTANCE = AutonomousOpsEngine()
    return _ENGINE_INSTANCE
