"""Plain-English 15-year-old-friendly narrative generator with Groq/OpenAI LLM enhancement."""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from backend.core.llm import get_effective_llm_config, llm_chat_json
from backend.core.schemas import PlainEnglishNarrative

logger = logging.getLogger(__name__)

_NARRATIVE_CACHE: dict[str, PlainEnglishNarrative] = {}
_MAX_CACHE = 256


async def maybe_polish_with_llm(
    narrative: PlainEnglishNarrative,
    *,
    cache_key: Optional[str] = None,
    context_json: Optional[str] = None,
    db: Optional[Session] = None,
) -> PlainEnglishNarrative:
    """Enhance a narrative using Groq (default) or UI-configured Corporate OpenAI.

    Always falls back cleanly to the deterministic template so explanations are 100%
    available offline and in tests without any external API key.
    """
    cfg = get_effective_llm_config(db)
    if not cfg.api_key:
        return narrative

    full_key = f"{cfg.provider}:{cfg.model}:{cache_key}" if cache_key else None
    if full_key and full_key in _NARRATIVE_CACHE:
        return _NARRATIVE_CACHE[full_key]

    try:
        prompt = (
            "You are an AI GPU Data Center Operations explainer. Rewrite the JSON narrative below so both "
            "an executive and a curious 15-year-old understand it effortlessly while preserving EVERY exact number, "
            "node/rack ID, error code, and automatic action taken. Return ONLY a JSON object with keys: "
            "plain_title, what_happened, everyday_analogy, why_it_matters, what_agent_did_automatically.\n\n"
            f"Base Narrative:\n{narrative.model_dump_json()}"
            + (f"\n\nExtra Telemetry Context:\n{context_json}" if context_json else "")
        )
        parsed, _ = await llm_chat_json(
            [
                {
                    "role": "system",
                    "content": "Respond with valid JSON only. Never invent metrics or change the action taken.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=1200,
            timeout=12.0,
            db=db,
        )
        if parsed:
            enhanced = PlainEnglishNarrative(
                plain_title=str(parsed.get("plain_title") or narrative.plain_title)[:240],
                what_happened=str(parsed.get("what_happened") or narrative.what_happened),
                everyday_analogy=str(parsed.get("everyday_analogy") or narrative.everyday_analogy),
                why_it_matters=str(parsed.get("why_it_matters") or narrative.why_it_matters),
                what_agent_did_automatically=str(
                    parsed.get("what_agent_did_automatically")
                    or narrative.what_agent_did_automatically
                ),
                verdict=narrative.verdict,
            )
            if full_key:
                if len(_NARRATIVE_CACHE) >= _MAX_CACHE:
                    _NARRATIVE_CACHE.clear()
                _NARRATIVE_CACHE[full_key] = enhanced
            return enhanced
    except Exception as exc:  # pragma: no cover - optional path
        logger.debug("Optional LLM narrative enhancement skipped: %s", exc)
    return narrative


def build_node_failure_narrative(
    *,
    node_id: str,
    gpu_id: str,
    gpu_model: str,
    xid_code: int,
    hbm_remapped: int,
    pcie_replay: float,
    nvlink_crc: int,
    ib_rate: int,
    future_72h_prob: float,
    realtime_fail: bool,
    is_lemon: bool,
    part_age_days: int,
    guardrail_reasons: list[str],
    recommended_action: str,
    repair_window_text: str,
) -> PlainEnglishNarrative:
    """Create a 15-year-old-friendly explanation for Agent 1 (Health Watchdog)."""
    pct = round(future_72h_prob * 100)

    if realtime_fail or guardrail_reasons:
        if xid_code == 79:
            title = f"GPU unplugged itself on {node_id}"
            what = (
                f"Chip {gpu_id} ({gpu_model}) stopped talking to the main computer board "
                f"(Xid 79 error) and hit {pcie_replay:.1f} data retry storms per minute."
            )
            analogy = (
                "Like a gaming graphics card coming slightly loose from its slot mid-match "
                "so the screen suddenly goes black."
            )
        elif xid_code == 64 or hbm_remapped >= 490:
            title = f"Memory spare lanes maxed out on {node_id}"
            what = (
                f"Chip {gpu_id} has used {hbm_remapped} out of 512 emergency memory repair lanes "
                f"(Xid {xid_code or 64}), leaving almost zero spares."
            )
            analogy = (
                "Like a highway that had to close 490 out of 512 lanes for potholes — "
                "traffic can't safely get through anymore."
            )
        elif xid_code in (48, 95):
            title = f"Memory math error detected on {node_id}"
            what = (
                f"Chip {gpu_id} hit an unfixable memory error (Xid {xid_code}) with "
                f"{hbm_remapped} repaired memory rows."
            )
            analogy = (
                "Like a notebook page where the ink smudged so badly two numbers can't be told apart, "
                "so the AI stops before learning wrong answers."
            )
        elif xid_code == 74 or nvlink_crc > 100:
            title = f"GPU-to-GPU bridge glitching on {node_id}"
            what = (
                f"High-speed chip links on {gpu_id} logged {nvlink_crc} corrupted packets "
                f"(Xid {xid_code or 74})."
            )
            analogy = (
                "Like two teammates shouting across a noisy gym — words get scrambled and have to be repeated."
            )
        elif ib_rate < 400:
            title = f"Network fiber slowed down on {node_id}"
            what = (
                f"The network cable on {node_id} dropped from 400 Gbps down to {ib_rate} Gbps."
            )
            analogy = (
                "Like a 4-lane expressway suddenly shrinking to 1 or 2 lanes, creating a traffic jam for every nearby server."
            )
        else:
            title = f"Hardware red flag on {node_id}"
            what = (
                f"Health Watchdog caught critical hardware warning signs on {gpu_id}: "
                + "; ".join(guardrail_reasons[:2])
                + "."
            )
            analogy = (
                "Like a car's check-engine sensor flashing red because a part is overheating or slipping."
            )

        return PlainEnglishNarrative(
            plain_title=title,
            what_happened=what,
            everyday_analogy=analogy,
            why_it_matters=(
                "If an AI training job stays on a broken chip, hours of expensive math can crash or get corrupted."
            ),
            what_agent_did_automatically=(
                f"Watchdog flagged {node_id} for '{recommended_action}' and picked a safe maintenance slot: {repair_window_text}"
            ),
            verdict="CRITICAL_BLOCKED",
        )

    if future_72h_prob >= 0.55:
        lemon_note = (
            f" It also comes from a known faulty factory batch ({part_age_days} days old)."
            if is_lemon
            else ""
        )
        return PlainEnglishNarrative(
            plain_title=f"Early warning: {node_id} has a {pct}% chance of trouble within 3 days",
            what_happened=(
                f"Chip {gpu_id} is still running right now, but its error counters are creeping up "
                f"({hbm_remapped} repaired memory rows, {pcie_replay:.1f} PCIe retries/min, "
                f"{nvlink_crc} bridge errors).{lemon_note}"
            ),
            everyday_analogy=(
                "Like noticing a bicycle tire slowly losing air before a long ride — it rolls fine right now, "
                "but you want to patch it before it goes flat halfway up a hill."
            ),
            why_it_matters=(
                "Catching a weakening chip 1 to 3 days early lets us move AI jobs safely instead of suffering a surprise crash."
            ),
            what_agent_did_automatically=(
                f"Watchdog raised a 72-hour early warning and lined up a zero-disruption repair slot: {repair_window_text}"
            ),
            verdict="WATCH",
        )

    return PlainEnglishNarrative(
        plain_title=f"{node_id} is running smoothly",
        what_happened=(
            f"Chip {gpu_id} ({gpu_model}) shows clean memory ({hbm_remapped} repaired rows), "
            f"full 400 Gbps network speed, and only {pct}% 72-hour risk."
        ),
        everyday_analogy=(
            "Like a clean bill of health at a checkup — heart rate, temperature, and reflexes are all in the green zone."
        ),
        why_it_matters="Healthy chips keep AI training fast and reliable with zero wasted electricity.",
        what_agent_did_automatically="Watchdog verified all safety limits and kept the machine in active AI service.",
        verdict="HEALTHY",
    )


def build_power_thermal_narrative(
    *,
    rack_id: str,
    node_id: str,
    cooling_arch: str,
    is_sensor_fault: bool,
    sensor_reasons: list[str],
    is_thermal_emergency: bool,
    emergency_reasons: list[str],
    tlimit_c: float,
    hbm_temp_c: float,
    flow_lpm: float,
    pressure_kpa: float,
    rack_power_kw: float,
    rack_cap_kw: float,
    job_throttled: bool,
    active_job_id: str,
    recommended_action: str,
) -> PlainEnglishNarrative:
    """Create a 15-year-old-friendly explanation for Agent 2 (Cooling & Power Guardian)."""
    if is_sensor_fault:
        return PlainEnglishNarrative(
            plain_title=f"Broken thermometer on {rack_id} (chips are actually cool!)",
            what_happened=(
                f"A sensor on {rack_id} ({cooling_arch}) reported an impossible reading "
                f"({'; '.join(sensor_reasons)}), even though the GPU chips themselves are cool "
                f"(HBM memory {hbm_temp_c:.1f}°C, thermal headroom +{tlimit_c:.1f}°C)."
            ),
            everyday_analogy=(
                "Like a car dashboard saying the engine is frozen at -12°C while you're driving normally — "
                "the gauge wire is loose, not the engine."
            ),
            why_it_matters=(
                "Separating fake sensor glitches from real heat emergencies prevents shutting down healthy AI jobs by mistake."
            ),
            what_agent_did_automatically=(
                f"Guardian stayed strictly read-only, avoided panic shutdowns, and sent a '{recommended_action}' ticket to calibrate the sensor."
            ),
            verdict="SENSOR_FAULT",
        )

    if is_thermal_emergency:
        throttle_note = (
            f" Active job {active_job_id} had to slow down to protect the chips."
            if job_throttled
            else ""
        )
        return PlainEnglishNarrative(
            plain_title=f"Cooling or power overload on {rack_id}!",
            what_happened=(
                f"{rack_id} hit a real thermal/power alert ({'; '.join(emergency_reasons)}). "
                f"HBM temp is {hbm_temp_c:.1f}°C, thermal margin is {tlimit_c:.1f}°C, "
                f"power draw is {rack_power_kw:.1f}/{rack_cap_kw:.1f} kW.{throttle_note}"
            ),
            everyday_analogy=(
                "Like a laptop fan getting blocked during a heavy game or too many appliances plugged into one power strip — "
                "things heat up fast and slow down to avoid damage."
            ),
            why_it_matters=(
                "Overheating slows down AI training and can permanently damage expensive memory chips or trip rack circuit breakers."
            ),
            what_agent_did_automatically=(
                f"Guardian kept strict read-only safety (never touches valves directly) and dispatched a facility alert: {recommended_action}."
            ),
            verdict="CRITICAL_BLOCKED",
        )

    return PlainEnglishNarrative(
        plain_title=f"Cooling & power steady on {rack_id}",
        what_happened=(
            f"{rack_id} ({cooling_arch}) is comfortably cool with {tlimit_c:.1f}°C safety headroom, "
            f"HBM at {hbm_temp_c:.1f}°C, and power at {rack_power_kw:.1f}/{rack_cap_kw:.1f} kW "
            f"(coolant flow {flow_lpm:.2f} L/min, pressure {pressure_kpa:.1f} kPa)."
        ),
        everyday_analogy=(
            "Like a home AC keeping your room at a steady 22°C on a sunny afternoon without working overtime."
        ),
        why_it_matters="Steady cooling lets GPUs run at full speed without thermal slowdowns.",
        what_agent_did_automatically="Guardian logged normal rack baseline metrics and cleared cooling/power checks.",
        verdict="HEALTHY",
    )


def build_test_orchestration_narrative(
    *,
    run_id: str,
    cluster_id: str,
    node_id: str,
    gpu_model: str,
    nccl_pct: float,
    ib_pct: float,
    sdc_errors: int,
    retry_count: int,
    auto_retried: bool,
    quarantined: bool,
    passed: bool,
    gate_failures: list[str],
) -> PlainEnglishNarrative:
    """Create a 15-year-old-friendly explanation for Agent 3 (Cluster Launchpad)."""
    if quarantined:
        return PlainEnglishNarrative(
            plain_title=f"Repeat offender {node_id} locked in quarantine",
            what_happened=(
                f"Server {node_id} ({gpu_model}) failed factory launch checks {retry_count} times "
                f"({'; '.join(gate_failures) or 'repeated hardware errors'})."
            ),
            everyday_analogy=(
                "Like a school bus that broke down 3 times in a row — instead of hoping it works tomorrow, "
                "we park it in the repair garage until a mechanic replaces the broken part."
            ),
            why_it_matters=(
                "Putting an unreliable server into an AI supercomputer slows down all the healthy servers working beside it."
            ),
            what_agent_did_automatically=(
                f"Launchpad permanently quarantined {node_id} in the database, blocked cluster {cluster_id} handoff, and added it to the RMA repair board."
            ),
            verdict="CRITICAL_BLOCKED",
        )

    if not passed:
        if any("InfiniBand" in g or "IB" in g for g in gate_failures) and nccl_pct >= 92.0:
            title = f"Network cable flaw blocked {cluster_id} launch (even though speed looked okay)"
            analogy = (
                "Like a bridge that still lets cars across fast today, but a safety inspector spotted a cracked cable — "
                "you close the lane before rush hour starts."
            )
        elif sdc_errors > 0:
            title = f"Silent math mistake caught on {node_id} during 24h burn-in"
            analogy = (
                "Like a calculator that never crashes, yet silently answers 2 + 2 = 4.0001 once in a million tries."
            )
        else:
            title = f"{cluster_id} held at launch gate ({node_id})"
            analogy = (
                "Like an airplane failing its pre-flight checklist — passengers don't board until every green light is on."
            )
        return PlainEnglishNarrative(
            plain_title=title,
            what_happened=(
                f"Run {run_id} on {node_id} ({gpu_model}) did not clear every launch gate: "
                f"{'; '.join(gate_failures)}. (Network speed: {nccl_pct:.1f}%, InfiniBand fabric: {ib_pct:.1f}%, math errors: {sdc_errors})."
            ),
            everyday_analogy=analogy,
            why_it_matters="Every single link and chip must pass 100% before customer AI workloads are allowed on the cluster.",
            what_agent_did_automatically=(
                f"Launchpad blocked promotion to production, held {node_id} in triage, and "
                + ("scheduled an automatic transient retry." if auto_retried else "routed it to engineering triage.")
            ),
            verdict="CRITICAL_BLOCKED",
        )

    if auto_retried:
        return PlainEnglishNarrative(
            plain_title=f"{node_id} passed after automatic retry!",
            what_happened=(
                f"Run {run_id} hit a brief hiccup on {node_id} ({gpu_model}), retried automatically "
                f"(attempt #{retry_count}), and then passed all gates: {nccl_pct:.1f}% GPU-to-GPU speed, "
                f"{ib_pct:.1f}% network health, 0 math errors."
            ),
            everyday_analogy=(
                "Like rebooting a Wi-Fi router once when a connection flickers, and watching it run rock-solid afterward."
            ),
            why_it_matters="Auto-retrying tiny hiccups saves engineers hours while still catching real defects.",
            what_agent_did_automatically=(
                f"Launchpad cleared {node_id} and queued cluster {cluster_id} for final engineer handoff approval."
            ),
            verdict="ACTION_TAKEN",
        )

    return PlainEnglishNarrative(
        plain_title=f"{cluster_id} passed every launch check — Ready for AI!",
        what_happened=(
            f"Run {run_id} on {node_id} ({gpu_model}) cleared Firmware, Seatrial, DCGM stress, "
            f"{nccl_pct:.1f}% GPU speed (goal >= 92%), 100% InfiniBand network health, and 24-hour burn-in with 0 silent errors."
        ),
        everyday_analogy=(
            "Like a brand-new rocket passing every countdown test — fuel, computers, engines, and radios are all GO."
        ),
        why_it_matters="Customers get peak AI performance from minute one with zero surprise failures.",
        what_agent_did_automatically=f"Launchpad promoted {cluster_id} to AWAITING_ENGINEER_HANDOFF_APPROVAL.",
        verdict="HEALTHY",
    )
