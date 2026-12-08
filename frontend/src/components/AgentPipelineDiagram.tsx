import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertOctagon,
  ArrowUpRight,
  Check,
  CheckCircle2,
  Code2,
  Copy,
  Cpu,
  Flame,
  GitBranch,
  Lock,
  Rocket,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { AutonomousDecision, DashboardOverview } from '../types/api';

interface AgentPipelineDiagramProps {
  overview: DashboardOverview;
  viewMode: 'simple' | 'architect';
}

type StageKey = 'ingest' | 'a1' | 'a2' | 'a3' | 'sup' | 'a4' | 'auto' | 'hitl';

function latestByAgent(
  decisions: AutonomousDecision[],
  agentNames: string[]
): AutonomousDecision | undefined {
  return decisions.find((d) => agentNames.includes(d.agent_name));
}

export const AgentPipelineDiagram: React.FC<AgentPipelineDiagramProps> = ({
  overview,
  viewMode,
}) => {
  const [showMermaidCode, setShowMermaidCode] = useState(false);
  const [copied, setCopied] = useState(false);
  const [selectedStage, setSelectedStage] = useState<StageKey>('sup');

  const {
    engine,
    kpi_summary,
    recent_decisions,
    active_quarantines,
    pending_hitl_actions = [],
    node_heatmap,
  } = overview;

  const a1Decision = latestByAgent(recent_decisions, ['node_failure_watchdog']);
  const a2Decision = latestByAgent(recent_decisions, ['power_thermal_guardian']);
  const a3Decision = latestByAgent(recent_decisions, ['test_orchestrator']);
  const supDecision = latestByAgent(recent_decisions, ['supervisor_correlator']);
  const a4Decision = latestByAgent(recent_decisions, ['alert_triage_agent']);

  const criticalCount = engine.critical_nodes ?? 0;
  const warningCount = engine.warning_nodes ?? 0;
  const activeIncidents = kpi_summary.active_incidents ?? 0;
  const criticalIncidents = kpi_summary.critical_incidents ?? 0;
  const pendingHitlCount = kpi_summary.pending_hitl_count ?? pending_hitl_actions.length;
  const verifiedResolvedCount = node_heatmap.filter((n) => n.lifecycle_stage === 'RESOLVED').length;
  const activeRemediatingCount = node_heatmap.filter(
    (n) =>
      n.lifecycle_stage === 'ALERT_RAISED' ||
      n.lifecycle_stage === 'REMEDIATING' ||
      n.lifecycle_stage === 'BENCHMARK_TESTING'
  ).length;

  const isLive = !engine.paused;

  const mermaidSource = useMemo(() => {
    return [
      'flowchart LR',
      `    ING["Telemetry Tick #${engine.current_tick}\\n${engine.total_nodes} nodes | ${overview.rack_heatmap.length} racks"]`,
      `    A1["1. Health Watchdog\\n${kpi_summary.at_risk_72h_nodes} at-risk | ${criticalCount} critical"]`,
      `    A2["2. Cooling & Power\\n${kpi_summary.sensor_faults_isolated} sensor faults | ${kpi_summary.throttled_jobs_active} throttled"]`,
      `    A3["3. Cluster Launchpad\\n${kpi_summary.bringup_pass_rate_pct}% pass | ${active_quarantines.length} quarantined"]`,
      `    SUP["Supervisor Correlator\\nHealth ${overview.cluster_health_score.toFixed(1)}/100"]`,
      `    A4["4. Alert Triage & Verify\\n${activeIncidents} open (${criticalIncidents} P1) | ${kpi_summary.noise_reduction_pct ?? 0}% noise cut"]`,
      `    AUTO["Auto-Verified Pool\\n${verifiedResolvedCount} restored (4/4 pass)"]`,
      `    HITL["HITL / RMA Gate\\n${pendingHitlCount} pending sign-off"]`,
      '    ING --> A1',
      '    ING --> A2',
      '    ING --> A3',
      '    A1 --> SUP',
      '    A2 --> SUP',
      '    A3 --> SUP',
      '    SUP --> A4',
      '    A4 -->|4/4 Benchmarks Pass| AUTO',
      '    A4 -->|Escalated / Gate Fail| HITL',
    ].join('\n');
  }, [
    engine.current_tick,
    engine.total_nodes,
    overview.rack_heatmap.length,
    overview.cluster_health_score,
    kpi_summary.at_risk_72h_nodes,
    kpi_summary.sensor_faults_isolated,
    kpi_summary.throttled_jobs_active,
    kpi_summary.bringup_pass_rate_pct,
    kpi_summary.noise_reduction_pct,
    criticalCount,
    active_quarantines.length,
    activeIncidents,
    criticalIncidents,
    verifiedResolvedCount,
    pendingHitlCount,
  ]);

  const statusTone = (isCrit: boolean, isWarn: boolean) => {
    if (isCrit) {
      return {
        border: 'border-rose-400/90 dark:border-rose-700/90',
        bg: 'bg-rose-50/80 dark:bg-rose-950/35',
        pill: 'bg-rose-600 text-white',
        stroke: '#f43f5e',
        label: 'CRITICAL',
      };
    }
    if (isWarn) {
      return {
        border: 'border-amber-400/90 dark:border-amber-700/90',
        bg: 'bg-amber-50/80 dark:bg-amber-950/35',
        pill: 'bg-amber-500 text-slate-950',
        stroke: '#f59e0b',
        label: 'WATCH',
      };
    }
    return {
      border: 'border-emerald-300 dark:border-emerald-800/90',
      bg: 'bg-emerald-50/60 dark:bg-emerald-950/25',
      pill: 'bg-emerald-600 text-white',
      stroke: '#10b981',
      label: 'NOMINAL',
    };
  };

  const a1Tone = statusTone(criticalCount > 0, warningCount > 0 || kpi_summary.at_risk_72h_nodes > 0);
  const a2Tone = statusTone(kpi_summary.throttled_jobs_active > 0, kpi_summary.sensor_faults_isolated > 0);
  const a3Tone = statusTone(engine.quarantined_nodes_count > 0, engine.cluster_held_nodes_count > 0);
  const supTone = statusTone(
    overview.cluster_health_score < 65,
    overview.cluster_health_score < 85 || Boolean(supDecision)
  );
  const a4Tone = statusTone(criticalIncidents > 0, activeIncidents > 0 || activeRemediatingCount > 0);

  const stageInspector = useMemo(() => {
    switch (selectedStage) {
      case 'ingest':
        return {
          title: `Telemetry Stream — Tick #${engine.current_tick}`,
          badge: engine.paused ? 'PAUSED' : 'STREAMING LIVE',
          summary: `Streaming ${engine.total_nodes} GPU nodes and ${overview.rack_heatmap.length} cooling racks at ${engine.sim_timestamp_utc} (${engine.last_tick_duration_ms}ms pipeline cycle).`,
          actionText: 'Feeds synchronized telemetry slices into Health Watchdog, Cooling & Power Guardian, and Cluster Launchpad simultaneously.',
          linkTo: '/dashboard',
          linkLabel: 'Mission Control',
        };
      case 'a1':
        return {
          title: a1Decision?.plain_title || 'Agent 1 — Health Watchdog',
          badge: `${kpi_summary.at_risk_72h_nodes} at-risk ≤72h • ${criticalCount} critical`,
          summary:
            a1Decision?.what_happened ||
            `LightGBM+XGBoost ensemble evaluating ${engine.total_nodes} nodes for XID errors, HBM row remaps, and PCIe replay storms.`,
          actionText:
            a1Decision?.what_agent_did_automatically ||
            'Monitors 72-hour failure horizons and books zero-disruption repair windows.',
          linkTo: '/agents/node-failure',
          linkLabel: 'Open Health Watchdog',
        };
      case 'a2':
        return {
          title: a2Decision?.plain_title || 'Agent 2 — Cooling & Power Guardian',
          badge: `${kpi_summary.sensor_faults_isolated} sensor faults • ${kpi_summary.throttled_jobs_active} throttled`,
          summary:
            a2Decision?.what_happened ||
            `Evaluating rack thermal headroom, CDU coolant flow, and power draw (${kpi_summary.avg_energy_kwh_per_gpu_hr} kWh/GPU-hr).`,
          actionText:
            a2Decision?.what_agent_did_automatically ||
            'Separates broken sensor spikes from real thermal emergencies in strict read-only safety mode.',
          linkTo: '/agents/power-thermal',
          linkLabel: 'Open Cooling & Power',
        };
      case 'a3':
        return {
          title: a3Decision?.plain_title || 'Agent 3 — Cluster Launchpad',
          badge: `${kpi_summary.bringup_pass_rate_pct}% bring-up pass • ${active_quarantines.length} quarantined`,
          summary:
            a3Decision?.what_happened ||
            'Running 6-step bring-up qualification gates (Firmware, Seatrial, DCGM L2–L4, NCCL >= 92%, 100% IB Fabric, Burn-In).',
          actionText:
            a3Decision?.what_agent_did_automatically ||
            'Auto-retries transient glitches up to 2x and locks repeat offenders in persistent quarantine.',
          linkTo: '/agents/test-orchestration',
          linkLabel: 'Open Cluster Launchpad',
        };
      case 'a4':
        return {
          title: a4Decision?.plain_title || 'Agent 4 — Alert Triage & 4-Benchmark Verification',
          badge: `${activeIncidents} open (${criticalIncidents} P1) • ${kpi_summary.noise_reduction_pct ?? 0}% noise cut`,
          summary:
            a4Decision?.what_happened ||
            `Deduplicates alert chatter (${kpi_summary.duplicate_alerts_suppressed ?? 0} duplicates muted), correlates rack/CDU cascades, and dispatches RBAC repair tickets.`,
          actionText:
            a4Decision?.what_agent_did_automatically ||
            'Executes closed-loop recovery and runs 4 deterministic production benchmarks (DCGM L3, NCCL, Thermal Soak, PCIe/Kubelet).',
          linkTo: '/agents/alert-triage',
          linkLabel: 'Open Alert Triage Agent',
        };
      case 'auto':
        return {
          title: 'Closed-Loop Verified Restoration Pool',
          badge: `${verifiedResolvedCount} node(s) passed 4/4 benchmarks`,
          summary:
            'Nodes that pass all 4 deterministic production benchmarks (0 DBE/XID, >= 92% NCCL BW, < 82°C soak, Kubelet Ready) are uncordoned automatically.',
          actionText:
            'Feeds confirmed recovery telemetry back into Agent 1 self-learning ML buffer without manual tickets.',
          linkTo: '/agents/alert-triage',
          linkLabel: 'Run Verification in Triage',
        };
      case 'hitl':
        return {
          title: 'Human-in-the-Loop (HITL) Engineering & RMA Gate',
          badge: `${pendingHitlCount} pending approval(s)`,
          summary:
            'Persistent hardware faults, P1 incidents, or failed post-fix benchmarks stay safely locked in quarantine awaiting explicit SRE/Admin approval.',
          actionText:
            'Review failing telemetry and approve RMA dispatch or Override & Clear directly from Alert Triage or Tile Inspector.',
          linkTo: '/agents/alert-triage',
          linkLabel: 'Review Approvals & Tickets',
        };
      case 'sup':
      default:
        return {
          title: supDecision?.plain_title || 'LangGraph Supervisor Correlator',
          badge: `Fleet Health ${overview.cluster_health_score.toFixed(1)} / 100`,
          summary:
            supDecision?.what_happened ||
            'Merges cross-agent signals across Watchdog, Cooling & Power, and Cluster Launchpad to detect compounding node + rack failures.',
          actionText:
            supDecision?.what_agent_did_automatically ||
            'Routes correlated alerts to Agent 4 for deduplication, ticketing, and closed-loop remediation.',
          linkTo: '/agents/alert-triage',
          linkLabel: 'Inspect Correlated Incidents',
        };
    }
  }, [
    selectedStage,
    engine,
    overview.rack_heatmap.length,
    overview.cluster_health_score,
    kpi_summary,
    criticalCount,
    active_quarantines.length,
    activeIncidents,
    criticalIncidents,
    verifiedResolvedCount,
    pendingHitlCount,
    a1Decision,
    a2Decision,
    a3Decision,
    a4Decision,
    supDecision,
  ]);

  const handleCopyMermaid = async () => {
    try {
      await navigator.clipboard.writeText(mermaidSource);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard blocked in non-HTTPS context
    }
  };

  const ringIfSelected = (key: StageKey) =>
    selectedStage === key ? 'ring-2 ring-indigo-500 ring-offset-2 dark:ring-offset-slate-950' : '';

  return (
    <div className="card-surface p-5" data-testid="agent-pipeline-diagram">
      {/* Header */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
            <GitBranch className="h-4 w-4" />
            <span>
              {viewMode === 'simple'
                ? 'Live Multi-Agent Flow — Who Is Doing What Right Now'
                : 'LangGraph 4-Agent Execution Graph (Live Tick Pipeline)'}
            </span>
            <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200">
              {engine.speed_multiplier}x • {engine.last_tick_duration_ms}ms
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            {viewMode === 'simple'
              ? 'Click any stage to read its full live action below, or click "Open →" on any agent card to jump into its workspace.'
              : 'Live telemetry fans out across Agents 1–3, converges in the Supervisor Correlator, flows into Agent 4 Triage & 4-Benchmark Verification, and branches to Auto-Verified Pool or HITL Gate.'}
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowMermaidCode((prev) => !prev)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-bold text-slate-600 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          <Code2 className="h-3.5 w-3.5" />
          <span>{showMermaidCode ? 'Hide Mermaid Code' : 'Mermaid Source'}</span>
        </button>
      </div>

      {/* Mermaid-Style Flowchart — Responsive Full-Width (Zero Horizontal Scrollbar) */}
      <div className="w-full pb-1">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:gap-0">
          {/* STAGE 1: INGEST */}
          <div className="min-w-0 lg:flex-[1.05]">
            <button
              type="button"
              onClick={() => setSelectedStage('ingest')}
              className={`w-full rounded-2xl border-2 border-indigo-400/80 bg-indigo-50/80 p-3 text-left transition hover:shadow-md dark:border-indigo-700 dark:bg-indigo-950/35 ${ringIfSelected('ingest')}`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="inline-flex items-center gap-1 text-[11px] font-extrabold text-indigo-700 dark:text-indigo-300">
                  <Activity className={`h-3.5 w-3.5 shrink-0 ${isLive ? 'animate-pulse' : ''}`} />
                  INGEST
                </span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[9px] font-black ${
                    isLive ? 'bg-indigo-600 text-white' : 'bg-slate-600 text-white'
                  }`}
                >
                  {isLive ? 'LIVE' : 'PAUSED'}
                </span>
              </div>
              <div className="mt-2 truncate text-base font-black text-slate-900 dark:text-white xl:text-lg">
                Tick #{engine.current_tick}
              </div>
              <div className="mt-0.5 truncate font-mono text-[10px] text-slate-500">
                {engine.sim_timestamp_utc}
              </div>
              <div className="mt-2 truncate text-[11px] font-semibold text-slate-700 dark:text-slate-300">
                {engine.total_nodes} nodes • {overview.rack_heatmap.length} racks
              </div>
            </button>
          </div>

          {/* SVG CONNECTOR 1 -> 3 (Fan-Out) */}
          <svg className="hidden h-[228px] w-7 shrink-0 lg:block xl:w-9" viewBox="0 0 36 228" fill="none">
            <defs>
              <marker id="arr-a1" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill={a1Tone.stroke} />
              </marker>
              <marker id="arr-a2" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill={a2Tone.stroke} />
              </marker>
              <marker id="arr-a3" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill={a3Tone.stroke} />
              </marker>
            </defs>
            <path
              d="M 1 114 C 18 114, 16 36, 33 36"
              stroke={a1Tone.stroke}
              strokeWidth="2"
              strokeOpacity="0.8"
              markerEnd="url(#arr-a1)"
              className={isLive ? 'flow-line-animated' : ''}
            />
            <path
              d="M 1 114 L 33 114"
              stroke={a2Tone.stroke}
              strokeWidth="2"
              strokeOpacity="0.8"
              markerEnd="url(#arr-a2)"
              className={isLive ? 'flow-line-animated' : ''}
            />
            <path
              d="M 1 114 C 18 114, 16 192, 33 192"
              stroke={a3Tone.stroke}
              strokeWidth="2"
              strokeOpacity="0.8"
              markerEnd="url(#arr-a3)"
              className={isLive ? 'flow-line-animated' : ''}
            />
          </svg>

          {/* STAGE 2: PARALLEL AGENTS 1, 2, 3 */}
          <div className="min-w-0 space-y-2.5 lg:flex-[1.5]">
            {/* Agent 1 */}
            <div
              onClick={() => setSelectedStage('a1')}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => e.key === 'Enter' && setSelectedStage('a1')}
              className={`cursor-pointer rounded-xl border-2 p-2.5 transition hover:shadow-md ${a1Tone.border} ${a1Tone.bg} ${ringIfSelected('a1')}`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="inline-flex items-center gap-1.5 text-xs font-extrabold text-slate-900 dark:text-white">
                  <Cpu className="h-3.5 w-3.5 text-indigo-500" />
                  1. Health Watchdog
                </span>
                <span className={`rounded-full px-1.5 py-0.5 text-[9px] font-black ${a1Tone.pill}`}>
                  {a1Tone.label}
                </span>
              </div>
              <div className="mt-1 flex items-center justify-between text-[11px] font-semibold text-slate-700 dark:text-slate-200">
                <span>
                  {kpi_summary.at_risk_72h_nodes} at-risk ≤72h • {criticalCount} crit
                </span>
                <Link
                  to="/agents/node-failure"
                  onClick={(e) => e.stopPropagation()}
                  className="inline-flex items-center gap-0.5 text-[10px] font-bold text-indigo-600 hover:underline dark:text-indigo-400"
                >
                  Open <ArrowUpRight className="h-3 w-3" />
                </Link>
              </div>
            </div>

            {/* Agent 2 */}
            <div
              onClick={() => setSelectedStage('a2')}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => e.key === 'Enter' && setSelectedStage('a2')}
              className={`cursor-pointer rounded-xl border-2 p-2.5 transition hover:shadow-md ${a2Tone.border} ${a2Tone.bg} ${ringIfSelected('a2')}`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="inline-flex items-center gap-1.5 text-xs font-extrabold text-slate-900 dark:text-white">
                  <Flame className="h-3.5 w-3.5 text-cyan-500" />
                  2. Cooling &amp; Power
                </span>
                <span className={`rounded-full px-1.5 py-0.5 text-[9px] font-black ${a2Tone.pill}`}>
                  {a2Tone.label}
                </span>
              </div>
              <div className="mt-1 flex items-center justify-between text-[11px] font-semibold text-slate-700 dark:text-slate-200">
                <span>
                  {kpi_summary.sensor_faults_isolated} sensor • {kpi_summary.throttled_jobs_active} throttled
                </span>
                <Link
                  to="/agents/power-thermal"
                  onClick={(e) => e.stopPropagation()}
                  className="inline-flex items-center gap-0.5 text-[10px] font-bold text-cyan-600 hover:underline dark:text-cyan-400"
                >
                  Open <ArrowUpRight className="h-3 w-3" />
                </Link>
              </div>
            </div>

            {/* Agent 3 */}
            <div
              onClick={() => setSelectedStage('a3')}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => e.key === 'Enter' && setSelectedStage('a3')}
              className={`cursor-pointer rounded-xl border-2 p-2.5 transition hover:shadow-md ${a3Tone.border} ${a3Tone.bg} ${ringIfSelected('a3')}`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="inline-flex items-center gap-1.5 text-xs font-extrabold text-slate-900 dark:text-white">
                  <Rocket className="h-3.5 w-3.5 text-emerald-500" />
                  3. Cluster Launchpad
                </span>
                <span className={`rounded-full px-1.5 py-0.5 text-[9px] font-black ${a3Tone.pill}`}>
                  {a3Tone.label}
                </span>
              </div>
              <div className="mt-1 flex items-center justify-between text-[11px] font-semibold text-slate-700 dark:text-slate-200">
                <span>
                  {kpi_summary.bringup_pass_rate_pct}% pass • {active_quarantines.length} locked
                </span>
                <Link
                  to="/agents/test-orchestration"
                  onClick={(e) => e.stopPropagation()}
                  className="inline-flex items-center gap-0.5 text-[10px] font-bold text-emerald-600 hover:underline dark:text-emerald-400"
                >
                  Open <ArrowUpRight className="h-3 w-3" />
                </Link>
              </div>
            </div>
          </div>

          {/* SVG CONNECTOR 3 -> 1 (Fan-In to Supervisor) */}
          <svg className="hidden h-[228px] w-7 shrink-0 lg:block xl:w-9" viewBox="0 0 36 228" fill="none">
            <defs>
              <marker id="arr-sup" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill={supTone.stroke} />
              </marker>
            </defs>
            <path
              d="M 1 36 C 18 36, 16 114, 33 114"
              stroke={a1Tone.stroke}
              strokeWidth="2"
              strokeOpacity="0.8"
              markerEnd="url(#arr-sup)"
              className={isLive ? 'flow-line-animated' : ''}
            />
            <path
              d="M 1 114 L 33 114"
              stroke={a2Tone.stroke}
              strokeWidth="2"
              strokeOpacity="0.8"
              markerEnd="url(#arr-sup)"
              className={isLive ? 'flow-line-animated' : ''}
            />
            <path
              d="M 1 192 C 18 192, 16 114, 33 114"
              stroke={a3Tone.stroke}
              strokeWidth="2"
              strokeOpacity="0.8"
              markerEnd="url(#arr-sup)"
              className={isLive ? 'flow-line-animated' : ''}
            />
          </svg>

          {/* STAGE 3: SUPERVISOR CORRELATOR */}
          <div className="min-w-0 lg:flex-[1.15]">
            <button
              type="button"
              onClick={() => setSelectedStage('sup')}
              className={`w-full rounded-2xl border-2 p-3 text-left transition hover:shadow-md ${supTone.border} ${supTone.bg} ${ringIfSelected('sup')}`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="inline-flex items-center gap-1 truncate text-[11px] font-extrabold text-slate-900 dark:text-white">
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                  SUPERVISOR
                </span>
                <span className="shrink-0 rounded-full bg-slate-800 px-1.5 py-0.5 text-[9px] font-bold text-white dark:bg-slate-700">
                  CORRELATOR
                </span>
              </div>
              <div className="mt-2 text-base font-black text-slate-900 dark:text-white xl:text-lg">
                {overview.cluster_health_score.toFixed(1)}
                <span className="text-xs font-bold opacity-60"> / 100</span>
              </div>
              <div className="mt-1 truncate text-[11px] font-semibold text-slate-700 dark:text-slate-300">
                Cross-agent signal fusion
              </div>
              <div className="mt-1 truncate text-[10px] text-slate-500">
                {supDecision ? 'Active cascade linked' : 'Monitoring multi-layer state'}
              </div>
            </button>
          </div>

          {/* SVG CONNECTOR 1 -> 1 (Supervisor -> Agent 4) */}
          <svg className="hidden h-[228px] w-6 shrink-0 lg:block xl:w-8" viewBox="0 0 32 228" fill="none">
            <defs>
              <marker id="arr-a4" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill={a4Tone.stroke} />
              </marker>
            </defs>
            <path
              d="M 1 114 L 29 114"
              stroke={a4Tone.stroke}
              strokeWidth="2.2"
              strokeOpacity="0.85"
              markerEnd="url(#arr-a4)"
              className={isLive ? 'flow-line-animated' : ''}
            />
          </svg>

          {/* STAGE 4: AGENT 4 ALERT TRIAGE & VERIFICATION */}
          <div className="min-w-0 lg:flex-[1.2]">
            <div
              onClick={() => setSelectedStage('a4')}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => e.key === 'Enter' && setSelectedStage('a4')}
              className={`cursor-pointer rounded-2xl border-2 p-3 transition hover:shadow-md ${a4Tone.border} ${a4Tone.bg} ${ringIfSelected('a4')}`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="inline-flex items-center gap-1 truncate text-xs font-extrabold text-slate-900 dark:text-white">
                  <AlertOctagon className="h-3.5 w-3.5 shrink-0 text-rose-500" />
                  4. Alert Triage
                </span>
                <span className={`shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-black ${a4Tone.pill}`}>
                  {criticalIncidents > 0 ? `${criticalIncidents} P1` : a4Tone.label}
                </span>
              </div>
              <div className="mt-2 truncate text-base font-black text-slate-900 dark:text-white">
                {activeIncidents.toLocaleString()} open
              </div>
              <div className="mt-0.5 truncate text-[11px] font-semibold text-slate-700 dark:text-slate-200">
                {kpi_summary.noise_reduction_pct ?? 0}% noise cut • 4-bench gate
              </div>
              <div className="mt-1.5 flex items-center justify-between gap-1">
                <span className="truncate text-[10px] text-slate-500">
                  {activeRemediatingCount > 0 ? `${activeRemediatingCount} verifying now` : 'Closed-loop ready'}
                </span>
                <Link
                  to="/agents/alert-triage"
                  onClick={(e) => e.stopPropagation()}
                  className="inline-flex shrink-0 items-center gap-0.5 text-[10px] font-bold text-rose-600 hover:underline dark:text-rose-400"
                >
                  Open <ArrowUpRight className="h-3 w-3" />
                </Link>
              </div>
            </div>
          </div>

          {/* SVG CONNECTOR 1 -> 2 (Agent 4 Outcome Branches) */}
          <svg className="hidden h-[228px] w-7 shrink-0 lg:block xl:w-9" viewBox="0 0 36 228" fill="none">
            <defs>
              <marker id="arr-auto" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill="#10b981" />
              </marker>
              <marker id="arr-hitl" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill="#f59e0b" />
              </marker>
            </defs>
            <path
              d="M 1 114 C 18 114, 16 68, 33 68"
              stroke="#10b981"
              strokeWidth="2"
              strokeOpacity="0.85"
              markerEnd="url(#arr-auto)"
              className={isLive ? 'flow-line-animated' : ''}
            />
            <path
              d="M 1 114 C 18 114, 16 162, 33 162"
              stroke="#f59e0b"
              strokeWidth="2"
              strokeOpacity="0.85"
              markerEnd="url(#arr-hitl)"
              className={isLive ? 'flow-line-animated' : ''}
            />
          </svg>

          {/* STAGE 5: OUTCOME BRANCHES (AUTO-VERIFIED VS HITL GATE) */}
          <div className="min-w-0 space-y-3 lg:flex-[1.05]">
            <button
              type="button"
              onClick={() => setSelectedStage('auto')}
              className={`w-full rounded-xl border-2 border-emerald-400/80 bg-emerald-50/70 p-2.5 text-left transition hover:shadow-md dark:border-emerald-800 dark:bg-emerald-950/30 ${ringIfSelected('auto')}`}
            >
              <div className="flex items-center justify-between text-[11px] font-extrabold text-emerald-800 dark:text-emerald-300">
                <span className="inline-flex items-center gap-1">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Auto-Verified
                </span>
                <span className="rounded bg-emerald-600 px-1.5 py-0.5 text-[9px] text-white">
                  4/4 PASS
                </span>
              </div>
              <div className="mt-1 text-xs font-black text-slate-900 dark:text-white">
                {verifiedResolvedCount} restored
              </div>
              <div className="text-[10px] text-slate-500">Uncordoned + ML feedback</div>
            </button>

            <button
              type="button"
              onClick={() => setSelectedStage('hitl')}
              className={`w-full rounded-xl border-2 border-amber-400/80 bg-amber-50/70 p-2.5 text-left transition hover:shadow-md dark:border-amber-800 dark:bg-amber-950/30 ${ringIfSelected('hitl')}`}
            >
              <div className="flex items-center justify-between text-[11px] font-extrabold text-amber-800 dark:text-amber-300">
                <span className="inline-flex items-center gap-1">
                  <Lock className="h-3.5 w-3.5" />
                  HITL / RMA Gate
                </span>
                <span className="rounded bg-amber-500 px-1.5 py-0.5 text-[9px] font-black text-slate-950">
                  GATED
                </span>
              </div>
              <div className="mt-1 text-xs font-black text-slate-900 dark:text-white">
                {pendingHitlCount} awaiting approval
              </div>
              <div className="text-[10px] text-slate-500">Held for engineer sign-off</div>
            </button>
          </div>
        </div>
      </div>

      {/* Live Untruncated Stage Detail Bar */}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/90 px-4 py-3 text-xs dark:border-slate-800 dark:bg-slate-900/80">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-extrabold text-slate-900 dark:text-white">
              {stageInspector.title}
            </span>
            <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">
              {stageInspector.badge}
            </span>
          </div>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-700 dark:text-slate-300">
            {stageInspector.summary}
          </p>
          <p className="mt-0.5 text-[11px] font-semibold text-indigo-700 dark:text-indigo-300">
            {stageInspector.actionText}
          </p>
        </div>
        <Link
          to={stageInspector.linkTo}
          className="inline-flex shrink-0 items-center gap-1 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-indigo-700"
        >
          <span>{stageInspector.linkLabel}</span>
          <ArrowUpRight className="h-3.5 w-3.5" />
        </Link>
      </div>

      {/* Optional Raw Mermaid Source */}
      {showMermaidCode && (
        <div className="mt-3 rounded-xl border border-slate-200 bg-slate-950 p-3 text-[11px] text-emerald-300 dark:border-slate-700">
          <div className="mb-1.5 flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-slate-400">
            <span className="inline-flex items-center gap-1">
              <CheckCircle2 className="h-3 w-3 text-emerald-400" />
              Live Mermaid Diagram Definition (Tick #{engine.current_tick})
            </span>
            <button
              type="button"
              onClick={handleCopyMermaid}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-[10px] font-bold text-slate-200 hover:bg-slate-800"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
          </div>
          <pre className="overflow-x-auto font-mono leading-relaxed">{mermaidSource}</pre>
        </div>
      )}
    </div>
  );
};
