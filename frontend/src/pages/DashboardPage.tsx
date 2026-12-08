import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  BarChart3,
  Bot,
  CheckCircle2,
  Cpu,
  Flame,
  Lock,
  Rocket,
  ShieldAlert,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import { AgentPipelineDiagram } from '../components/AgentPipelineDiagram';
import { IncidentStoryDrawer } from '../components/IncidentStoryDrawer';
import { InfoTooltip } from '../components/InfoTooltip';
import { NarrativeCard } from '../components/NarrativeCard';
import { TelemetryHeatmap, TelemetryTileItem } from '../components/TelemetryHeatmap';
import { TileInspectorDrawer } from '../components/TileInspectorDrawer';
import { useAppSettings } from '../context/AppSettingsContext';
import { useLiveOps } from '../context/LiveOpsContext';
import {
  COOLING_HEATMAP_CATEGORIES,
  INCIDENT_HEATMAP_CATEGORIES,
  mapIncidentTileToItem,
  mapNodeHeatmapTile,
  mapRackHeatmapTile,
  NODE_HEATMAP_CATEGORIES,
} from '../utils/heatmapMappers';

export const DashboardPage: React.FC = () => {
  const { overview } = useLiveOps();
  const { viewMode } = useAppSettings();
  const navigate = useNavigate();
  const [goodputChartMode, setGoodputChartMode] = useState<'cluster' | 'trend'>('cluster');
  const [heatmapTab, setHeatmapTab] = useState<'nodes' | 'racks' | 'incidents'>('nodes');
  const [nodeCategory, setNodeCategory] = useState<string>('risk');
  const [rackCategory, setRackCategory] = useState<string>('temp');
  const [incidentCategory, setIncidentCategory] = useState<string>('severity');
  const [inspector, setInspector] = useState<{
    open: boolean;
    mode: 'node' | 'rack' | 'incident';
    entityId: string | null;
    incidentId?: string | null;
  }>({ open: false, mode: 'node', entityId: null, incidentId: null });
  const [storyDrawer, setStoryDrawer] = useState<{ open: boolean; entityId: string | null }>({
    open: false,
    entityId: null,
  });

  if (!overview) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-indigo-600 border-t-transparent" />
      </div>
    );
  }

  const {
    engine,
    kpi_summary,
    rack_heatmap,
    node_heatmap,
    incident_heatmap = [],
    pending_hitl_actions = [],
    recent_decisions,
    active_quarantines,
    goodput_throughput_comparison = [],
    goodput_throughput_history = [],
  } = overview;

  const avgThroughputPct =
    goodput_throughput_comparison.length > 0
      ? goodput_throughput_comparison.reduce((acc, c) => acc + c.throughput_pct, 0) /
        goodput_throughput_comparison.length
      : 0;
  const avgGoodputPct =
    goodput_throughput_comparison.length > 0
      ? goodput_throughput_comparison.reduce((acc, c) => acc + c.goodput_pct, 0) /
        goodput_throughput_comparison.length
      : 0;
  const avgWasteGapPct = Math.max(0, avgThroughputPct - avgGoodputPct);
  const avgNcclBusBw =
    goodput_throughput_comparison.length > 0
      ? goodput_throughput_comparison.reduce((acc, c) => acc + c.nccl_busbw_gbps, 0) /
        goodput_throughput_comparison.length
      : 0;

  const healthScore = overview.cluster_health_score;
  const healthBadge =
    healthScore >= 85
      ? { label: viewMode === 'simple' ? 'Fleet Healthy' : 'NOMINAL', color: 'text-emerald-600 dark:text-emerald-400', ring: 'border-emerald-500/30 bg-emerald-50 dark:bg-emerald-950/40' }
      : healthScore >= 65
      ? { label: viewMode === 'simple' ? 'Watch Closely' : 'DEGRADED', color: 'text-amber-600 dark:text-amber-400', ring: 'border-amber-500/30 bg-amber-50 dark:bg-amber-950/40' }
      : { label: viewMode === 'simple' ? 'Needs Attention' : 'CRITICAL', color: 'text-rose-600 dark:text-rose-400', ring: 'border-rose-500/30 bg-rose-50 dark:bg-rose-950/40' };

  const surfacedIssues = [
    ...node_heatmap
      .filter(
        (n) =>
          n.severity !== 'OK' ||
          (n.lifecycle_stage && n.lifecycle_stage !== 'RESOLVED')
      )
      .map((n) => ({
        kind: 'node' as const,
        id: n.node_id,
        clusterId: n.cluster_id,
        subtitle: `${n.cluster_id} / ${n.rack_id} • ${n.gpu_model}`,
        severity: n.severity,
        statusLabel: n.lifecycle_progress || n.severity_tier || n.severity,
        summary: n.plain_status,
        riskUsd: n.estimated_revenue_at_risk_usd ?? 0,
        hasLifecycle: Boolean(n.lifecycle_stage),
      })),
    ...rack_heatmap
      .filter((r) => r.severity !== 'OK')
      .map((r) => ({
        kind: 'rack' as const,
        id: r.rack_id,
        clusterId: r.cluster_id,
        subtitle: `${r.cluster_id} / ${r.cdu_id} • ${r.cooling_architecture}`,
        severity: r.severity,
        statusLabel: r.is_sensor_fault ? 'SENSOR FAULT' : r.severity_tier || r.severity,
        summary: r.plain_status,
        riskUsd: r.estimated_revenue_protected_usd ?? 0,
        hasLifecycle: false,
      })),
  ].sort((a, b) => {
    const rank = (s: string) => (s === 'CRITICAL' ? 0 : 1);
    return rank(a.severity) - rank(b.severity) || b.riskUsd - a.riskUsd;
  });

  return (
    <div className="space-y-6">
      {/* Hero Banner */}
      <div className="grid gap-4 lg:grid-cols-3">
        <div className={`card-surface flex items-center justify-between border-2 p-6 ${healthBadge.ring}`}>
          <div>
            <div className="flex items-center text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400">
              {viewMode === 'simple' ? 'Supercomputer Health Score' : 'Fleet Health Index'}
              <InfoTooltip metricKey="fleet_health" />
            </div>
            <div className={`mt-2 text-5xl font-black tracking-tight ${healthBadge.color}`}>
              {healthScore.toFixed(1)}
              <span className="text-xl font-bold opacity-70"> / 100</span>
            </div>
            <div className="mt-2 inline-flex items-center gap-1.5 text-xs font-bold">
              {healthScore >= 85 ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-500" />
              ) : (
                <AlertTriangle className="h-4 w-4 text-amber-500" />
              )}
              <span>{healthBadge.label}</span>
              <span className="text-slate-500 font-normal">
                • Sim Clock: {engine.sim_timestamp_utc}
              </span>
            </div>
          </div>
          <div className="text-right text-xs">
            <div className="font-bold text-emerald-600 dark:text-emerald-400">
              {engine.healthy_nodes} Green
            </div>
            <div className="font-bold text-amber-600 dark:text-amber-400">
              {engine.warning_nodes} Watch
            </div>
            <div className="font-bold text-rose-600 dark:text-rose-400">
              {engine.critical_nodes} Critical
            </div>
          </div>
        </div>

        {/* 4 Summary KPI Cards */}
        <div className="grid grid-cols-2 gap-4 lg:col-span-2 sm:grid-cols-4">
          <Link
            to="/agents/node-failure"
            className="card-surface p-4 transition hover:border-indigo-400"
          >
            <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
              <span>{viewMode === 'simple' ? '3-Day Warnings' : '72h At-Risk'}</span>
              <Cpu className="h-4 w-4 text-indigo-500" />
            </div>
            <div className="mt-2 text-2xl font-extrabold">{kpi_summary.at_risk_72h_nodes}</div>
            <div className="mt-1 text-[11px] text-slate-500">
              {viewMode === 'simple' ? 'GPUs needing early check' : 'Nodes flagged <=72h'}
            </div>
          </Link>

          <Link
            to="/agents/power-thermal"
            className="card-surface p-4 transition hover:border-cyan-400"
          >
            <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
              <span>{viewMode === 'simple' ? 'Fake Sensor Trips' : 'Sensor Faults'}</span>
              <Flame className="h-4 w-4 text-sky-500" />
            </div>
            <div className="mt-2 text-2xl font-extrabold">{kpi_summary.sensor_faults_isolated}</div>
            <div className="mt-1 text-[11px] text-slate-500">
              {viewMode === 'simple' ? 'Safely ignored false alarms' : 'Isolated from thermal'}
            </div>
          </Link>

          <Link
            to="/agents/test-orchestration"
            className="card-surface p-4 transition hover:border-emerald-400"
          >
            <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
              <span>{viewMode === 'simple' ? 'Launch Pass Rate' : 'Bring-Up Pass'}</span>
              <Rocket className="h-4 w-4 text-emerald-500" />
            </div>
            <div className="mt-2 text-2xl font-extrabold">
              {kpi_summary.bringup_pass_rate_pct}%
            </div>
            <div className="mt-1 text-[11px] text-slate-500">
              {engine.quarantined_nodes_count} quarantined • {engine.cluster_held_nodes_count} held
            </div>
          </Link>

          <Link to="/agents/power-thermal" className="card-surface p-4 transition hover:border-amber-400">
            <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
              <span>{viewMode === 'simple' ? 'Power / Chip' : 'kWh / GPU-hr'}</span>
              <Zap className="h-4 w-4 text-amber-500" />
            </div>
            <div className="mt-2 text-2xl font-extrabold">
              {kpi_summary.avg_energy_kwh_per_gpu_hr}
            </div>
            <div className="mt-1 text-[11px] text-slate-500">
              {kpi_summary.throttled_jobs_active} throttled jobs now
            </div>
          </Link>
        </div>
      </div>

      {/* Agent 4 Live Triage & Reliability Strip */}
      <div className="grid gap-4 md:grid-cols-2">
        <Link
          to="/agents/alert-triage"
          className="card-surface flex items-center justify-between p-4 transition hover:border-rose-400"
        >
          <div>
            <div className="flex items-center gap-1.5 text-xs font-bold text-rose-600 dark:text-rose-400">
              <AlertOctagon className="h-4 w-4" />
              <span>
                {viewMode === 'simple'
                  ? 'Agent 4 • Alert Triage & Remediation'
                  : 'Agent 4 • Alert Triage, Noise Reduction & 4-Benchmark Gate'}
              </span>
            </div>
            <div className="mt-1 text-xl font-black">
              {kpi_summary.active_incidents ?? 0} Active Incidents
              <span className="ml-2 text-xs font-semibold text-rose-600 dark:text-rose-400">
                ({kpi_summary.critical_incidents ?? 0} P1 Critical)
              </span>
            </div>
            <div className="mt-0.5 text-[11px] text-slate-500">
              {kpi_summary.duplicate_alerts_suppressed ?? 0} duplicate alerts muted •{' '}
              {kpi_summary.noise_reduction_pct ?? 0}% alert noise reduction
            </div>
          </div>
          <span className="rounded-xl bg-rose-50 px-3 py-1.5 text-xs font-bold text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
            Open Triage →
          </span>
        </Link>

        <Link
          to="/agents/power-thermal"
          className="card-surface flex items-center justify-between p-4 transition hover:border-cyan-400"
        >
          <div>
            <div className="flex items-center gap-1.5 text-xs font-bold text-cyan-600 dark:text-cyan-400">
              <Flame className="h-4 w-4" />
              <span>
                {viewMode === 'simple'
                  ? 'Fleet Cooling & Compute Efficiency'
                  : 'Cooling Efficiency & Goodput Preservation'}
              </span>
            </div>
            <div className="mt-1 text-xl font-black">
              {kpi_summary.avg_cooling_efficiency_pct ?? 95.0}% Efficiency
              <span className="ml-2 text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                ({Number(kpi_summary.total_power_savings_kw ?? 0).toFixed(1)} kW saved)
              </span>
            </div>
            <div className="mt-0.5 text-[11px] text-slate-500">
              {kpi_summary.sensor_faults_isolated} sensor faults isolated •{' '}
              {kpi_summary.throttled_jobs_active} throttled jobs active
            </div>
          </div>
          <span className="rounded-xl bg-cyan-50 px-3 py-1.5 text-xs font-bold text-cyan-700 dark:bg-cyan-950/60 dark:text-cyan-300">
            Cooling View →
          </span>
        </Link>
      </div>

      {/* Operational Capacity, Reliability & HITL KPI Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="card-surface p-3.5">
          <div className="flex items-center justify-between text-[11px] font-bold text-slate-500">
            <span>{viewMode === 'simple' ? 'GPU-Hours Saved' : 'GPU-Hours Protected'}</span>
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-500" />
          </div>
          <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
            {Number(kpi_summary.total_gpu_hours_saved ?? 0).toFixed(1)}h
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">
            {viewMode === 'simple' ? 'GPU-Hours at Risk' : 'Capacity Exposed'}
          </div>
          <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">
            {node_heatmap.reduce((acc, n) => acc + (n.gpu_hours_at_risk ?? 0), 0).toFixed(1)}h
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Active Healthy Nodes</div>
          <div className="mt-1 text-xl font-black text-indigo-600 dark:text-indigo-400">
            {engine.healthy_nodes} / {engine.total_nodes}
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Alert Noise Reduction</div>
          <div className="mt-1 text-xl font-black text-rose-600 dark:text-rose-400">
            {kpi_summary.noise_reduction_pct ?? 0}%
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="flex items-center justify-between text-[11px] font-bold text-slate-500">
            <span>Pending HITL Gates</span>
            <ShieldAlert className="h-3.5 w-3.5 text-amber-500" />
          </div>
          <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">
            {kpi_summary.pending_hitl_count ?? pending_hitl_actions.length}
          </div>
        </div>
      </div>

      {/* Live Interactive Mermaid-Style Multi-Agent Pipeline Diagram */}
      <AgentPipelineDiagram overview={overview} viewMode={viewMode} />

      {/* Goodput vs Throughput Comparison Across Clusters & Live Trend */}
      {goodput_throughput_comparison.length > 0 && (
        <div className="card-surface p-5" data-testid="goodput-throughput-comparison">
          <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
                <BarChart3 className="h-4 w-4" />
                <span>
                  {viewMode === 'simple'
                    ? 'Goodput vs Throughput Comparison — Useful Work vs Raw Speed'
                    : 'Cluster Goodput vs Fabric Throughput & Checkpoint Rollback Gap'}
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                {viewMode === 'simple'
                  ? 'Throughput shows how fast GPUs & cables are running; Goodput shows how much real AI training progress actually sticks. Click any cluster bar or straggler pill to jump straight to Agent 4 Triage.'
                  : 'Compares live NCCL/clock-adjusted throughput (%) against effective training goodput (%) after thermal throttling and XID/ECC rollback exposure. Click any cluster bar to drill into Agent 4.'}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-bold dark:border-slate-700 dark:bg-slate-800">
                <button
                  type="button"
                  onClick={() => setGoodputChartMode('cluster')}
                  className={`rounded-lg px-2.5 py-1 transition ${
                    goodputChartMode === 'cluster'
                      ? 'bg-white text-indigo-600 shadow-sm dark:bg-slate-900 dark:text-indigo-300'
                      : 'text-slate-600 dark:text-slate-300'
                  }`}
                >
                  By Cluster
                </button>
                <button
                  type="button"
                  onClick={() => setGoodputChartMode('trend')}
                  className={`rounded-lg px-2.5 py-1 transition ${
                    goodputChartMode === 'trend'
                      ? 'bg-white text-emerald-600 shadow-sm dark:bg-slate-900 dark:text-emerald-300'
                      : 'text-slate-600 dark:text-slate-300'
                  }`}
                >
                  Live Trend ({goodput_throughput_history.length} Ticks)
                </button>
              </div>
              <div className="grid grid-cols-4 gap-2 text-center text-[11px]">
                <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 px-3 py-1.5 dark:border-indigo-900 dark:bg-indigo-950/30">
                  <div className="font-bold text-slate-500">Throughput</div>
                  <div className="text-sm font-black text-indigo-700 dark:text-indigo-300">
                    {avgThroughputPct.toFixed(1)}%
                  </div>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 px-3 py-1.5 dark:border-emerald-900 dark:bg-emerald-950/30">
                  <div className="font-bold text-slate-500">Goodput</div>
                  <div className="text-sm font-black text-emerald-700 dark:text-emerald-300">
                    {avgGoodputPct.toFixed(1)}%
                  </div>
                </div>
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-1.5 dark:border-amber-900 dark:bg-amber-950/30">
                  <div className="font-bold text-slate-500">Waste Gap</div>
                  <div className="text-sm font-black text-amber-700 dark:text-amber-300">
                    {avgWasteGapPct.toFixed(1)}%
                  </div>
                </div>
                <div className="rounded-xl border border-cyan-200 bg-cyan-50/70 px-3 py-1.5 dark:border-cyan-900 dark:bg-cyan-950/30">
                  <div className="font-bold text-slate-500">Avg NCCL BW</div>
                  <div className="text-sm font-black text-cyan-700 dark:text-cyan-300">
                    {avgNcclBusBw.toFixed(0)} Gbps
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="h-64 w-full">
            {goodputChartMode === 'cluster' ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={goodput_throughput_comparison}
                  margin={{ top: 8, right: 16, left: 0, bottom: 4 }}
                  onClick={(state) => {
                    const label = state?.activeLabel;
                    if (!label) return;
                    const row = goodput_throughput_comparison.find((c) => c.cluster_id === label);
                    const q = new URLSearchParams({ cluster: String(label) });
                    if (row?.top_straggler_node) q.set('node', row.top_straggler_node);
                    navigate(`/agents/alert-triage?${q.toString()}`);
                  }}
                >
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="cluster_id" tick={{ fontSize: 11 }} />
                  <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 11 }} />
                  <Tooltip
                    formatter={(value: number, name: string) => [`${value}%`, name]}
                    labelFormatter={(label) => {
                      const row = goodput_throughput_comparison.find((c) => c.cluster_id === label);
                      return row
                        ? `${label} • NCCL ${row.nccl_busbw_gbps}/${row.target_busbw_gbps} Gbps • Gap ${row.efficiency_gap_pct}%${
                            row.top_straggler_reason ? ` • Straggler: ${row.top_straggler_reason}` : ''
                          }`
                        : String(label);
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: '12px' }} />
                  <Bar
                    dataKey="throughput_pct"
                    name="Raw Throughput (%)"
                    fill="#6366f1"
                    radius={[4, 4, 0, 0]}
                    className="cursor-pointer"
                  />
                  <Bar
                    dataKey="goodput_pct"
                    name="Effective Goodput (%)"
                    fill="#10b981"
                    radius={[4, 4, 0, 0]}
                    className="cursor-pointer"
                  />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart
                  data={goodput_throughput_history}
                  margin={{ top: 8, right: 16, left: 0, bottom: 4 }}
                >
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                  <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 11 }} />
                  <Tooltip
                    formatter={(value: number, name: string) => [`${value}%`, name]}
                    labelFormatter={(lbl) => `Tick ${String(lbl).replace('T', '#')}`}
                  />
                  <Legend wrapperStyle={{ fontSize: '12px' }} />
                  <Area
                    type="monotone"
                    dataKey="throughput_pct"
                    name="Fleet Throughput (%)"
                    stroke="#6366f1"
                    fill="#6366f1"
                    fillOpacity={0.18}
                    strokeWidth={2}
                  />
                  <Area
                    type="monotone"
                    dataKey="goodput_pct"
                    name="Fleet Effective Goodput (%)"
                    stroke="#10b981"
                    fill="#10b981"
                    fillOpacity={0.25}
                    strokeWidth={2.5}
                  />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>

          {/* Top Stragglers Dragging Goodput — Direct 1-Click Triage Links */}
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-200/70 pt-3 text-[11px] dark:border-slate-800">
            <span className="font-extrabold text-slate-600 dark:text-slate-300">
              Biggest Goodput Stragglers:
            </span>
            {[...goodput_throughput_comparison]
              .sort((a, b) => b.efficiency_gap_pct - a.efficiency_gap_pct)
              .slice(0, 4)
              .map((c) => {
                const q = new URLSearchParams({ cluster: c.cluster_id });
                if (c.top_straggler_node) q.set('node', c.top_straggler_node);
                return (
                  <Link
                    key={c.cluster_id}
                    to={`/agents/alert-triage?${q.toString()}`}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50/70 px-2.5 py-1 font-bold text-amber-900 transition hover:border-rose-400 hover:bg-rose-50 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
                  >
                    <span className="font-mono">{c.cluster_id}</span>
                    <span className="text-rose-600 dark:text-rose-400">-{c.efficiency_gap_pct}% gap</span>
                    {c.top_straggler_node && (
                      <span className="text-slate-600 dark:text-slate-300">
                        • Fix {c.top_straggler_node} →
                      </span>
                    )}
                  </Link>
                );
              })}
          </div>
        </div>
      )}

      {/* Live Surfaced Issues — Automatically Surfaces Flagged Nodes & Racks */}
      <div className="card-surface p-4" data-testid="live-surfaced-issues">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldAlert
              className={`h-4 w-4 ${
                surfacedIssues.length > 0 ? 'text-rose-500 animate-pulse' : 'text-emerald-500'
              }`}
            />
            <h2 className="text-sm font-extrabold text-slate-900 dark:text-white">
              {viewMode === 'simple'
                ? `Live Problems Surfaced Now (${surfacedIssues.length})`
                : `Active Anomalies Surfaced Across Telemetry Stream (${surfacedIssues.length})`}
            </h2>
          </div>
          <Link
            to="/agents/alert-triage"
            className="text-xs font-bold text-rose-600 hover:underline dark:text-rose-400"
          >
            Triage &amp; Run 4-Benchmark Verification in Agent 4 →
          </Link>
        </div>

        {surfacedIssues.length === 0 ? (
          <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-3.5 py-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-300">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>
              All {engine.total_nodes} nodes and {rack_heatmap.length} racks are currently healthy on Tick #{engine.current_tick}. Any fault detected by Agents 1–4 will automatically surface here.
            </span>
          </div>
        ) : (
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {surfacedIssues.slice(0, 6).map((issue) => (
              <div
                key={`${issue.kind}-${issue.id}`}
                className={`flex flex-col justify-between rounded-xl border p-3 ${
                  issue.severity === 'CRITICAL'
                    ? 'border-rose-300 bg-rose-50/70 dark:border-rose-900/70 dark:bg-rose-950/20'
                    : 'border-amber-300 bg-amber-50/70 dark:border-amber-900/70 dark:bg-amber-950/20'
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-black text-slate-900 dark:text-white">
                      {issue.id}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        issue.severity === 'CRITICAL'
                          ? 'bg-rose-600 text-white'
                          : 'bg-amber-200 text-amber-950 dark:bg-amber-900 dark:text-amber-100'
                      }`}
                    >
                      {issue.statusLabel}
                    </span>
                  </div>
                  <div className="mt-0.5 text-[10px] font-semibold text-slate-500">
                    {issue.subtitle}
                  </div>
                  <p className="mt-1.5 line-clamp-2 text-[11px] text-slate-700 dark:text-slate-300">
                    {issue.summary}
                  </p>
                </div>
                <div className="mt-2.5 flex items-center justify-between gap-2 pt-1.5 border-t border-slate-200/70 dark:border-slate-800/70">
                  <button
                    type="button"
                    onClick={() => {
                      if (issue.kind === 'node' && issue.hasLifecycle) {
                        setInspector((prev) => ({ ...prev, open: false }));
                        setStoryDrawer({ open: true, entityId: issue.id });
                      } else {
                        setStoryDrawer({ open: false, entityId: null });
                        setInspector({
                          open: true,
                          mode: issue.kind,
                          entityId: issue.id,
                          incidentId: null,
                        });
                      }
                    }}
                    className="text-[11px] font-bold text-indigo-600 hover:underline dark:text-indigo-400"
                  >
                    Inspect {issue.kind === 'node' ? 'Node' : 'Rack'}
                  </button>
                  <Link
                    to={`/agents/alert-triage?node=${encodeURIComponent(issue.id)}&cluster=${encodeURIComponent(issue.clusterId)}`}
                    className="text-[11px] font-bold text-rose-600 hover:underline dark:text-rose-400"
                  >
                    Open in Triage →
                  </Link>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Main Split: Interactive Reusable NOC Heatmap + Live Plain-English Story Feed */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: Reusable TelemetryHeatmap + Quarantines & HITL Summary */}
        <div className="space-y-4 lg:col-span-6">
          <TelemetryHeatmap
            title={
              viewMode === 'simple'
                ? 'Live Data Center Map (Click Any Tile)'
                : 'NOC Cluster Telemetry Heatmap'
            }
            subtitle="Click any tile to inspect telemetry history, LLM diagnosis & approve HITL actions."
            variant={heatmapTab === 'nodes' ? 'node' : 'rack'}
            items={
              heatmapTab === 'nodes'
                ? node_heatmap.map((n) => mapNodeHeatmapTile(n, nodeCategory))
                : heatmapTab === 'racks'
                ? rack_heatmap.map((r) => mapRackHeatmapTile(r, rackCategory))
                : incident_heatmap.map((t) => mapIncidentTileToItem(t, incidentCategory))
            }
            categories={
              heatmapTab === 'nodes'
                ? NODE_HEATMAP_CATEGORIES
                : heatmapTab === 'racks'
                ? COOLING_HEATMAP_CATEGORIES
                : INCIDENT_HEATMAP_CATEGORIES
            }
            activeCategory={
              heatmapTab === 'nodes'
                ? nodeCategory
                : heatmapTab === 'racks'
                ? rackCategory
                : incidentCategory
            }
            onCategoryChange={(cat) => {
              if (heatmapTab === 'nodes') setNodeCategory(cat);
              else if (heatmapTab === 'racks') setRackCategory(cat);
              else setIncidentCategory(cat);
            }}
            selectedId={storyDrawer.open ? storyDrawer.entityId : inspector.open ? inspector.entityId : null}
            onSelectTile={(item: TelemetryTileItem) => {
              if (heatmapTab === 'nodes' && item.lifecycleStage) {
                setInspector((prev) => ({ ...prev, open: false }));
                setStoryDrawer({ open: true, entityId: item.id });
                return;
              }
              const incMatch =
                heatmapTab === 'incidents'
                  ? incident_heatmap.find((x) => x.entity_id === item.id)?.incident_id ?? null
                  : null;
              setStoryDrawer({ open: false, entityId: null });
              setInspector({
                open: true,
                mode:
                  heatmapTab === 'nodes'
                    ? 'node'
                    : heatmapTab === 'racks'
                    ? 'rack'
                    : 'incident',
                entityId: item.id,
                incidentId: incMatch,
              });
            }}
            headerRightSlot={
              <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-bold dark:border-slate-700 dark:bg-slate-800">
                <button
                  type="button"
                  onClick={() => setHeatmapTab('nodes')}
                  className={`rounded-lg px-2.5 py-1 transition ${
                    heatmapTab === 'nodes'
                      ? 'bg-white text-indigo-600 shadow-sm dark:bg-slate-900 dark:text-indigo-300'
                      : 'text-slate-600 dark:text-slate-300'
                  }`}
                >
                  50 Nodes
                </button>
                <button
                  type="button"
                  onClick={() => setHeatmapTab('racks')}
                  className={`rounded-lg px-2.5 py-1 transition ${
                    heatmapTab === 'racks'
                      ? 'bg-white text-cyan-600 shadow-sm dark:bg-slate-900 dark:text-cyan-300'
                      : 'text-slate-600 dark:text-slate-300'
                  }`}
                >
                  25 Racks
                </button>
                <button
                  type="button"
                  onClick={() => setHeatmapTab('incidents')}
                  className={`rounded-lg px-2.5 py-1 transition ${
                    heatmapTab === 'incidents'
                      ? 'bg-white text-rose-600 shadow-sm dark:bg-slate-900 dark:text-rose-300'
                      : 'text-slate-600 dark:text-slate-300'
                  }`}
                >
                  Incidents
                </button>
              </div>
            }
          />

          {/* Pending HITL Approvals Quick Queue */}
          {pending_hitl_actions.length > 0 && (
            <div className="card-surface border-amber-200 bg-amber-50/50 p-4 dark:border-amber-900/60 dark:bg-amber-950/20">
              <div className="mb-2 flex items-center justify-between text-xs font-extrabold text-amber-900 dark:text-amber-200">
                <span className="flex items-center gap-1.5">
                  <ShieldAlert className="h-4 w-4 text-amber-600" />
                  HITL Approval Queue ({pending_hitl_actions.length} awaiting sign-off)
                </span>
                <span className="text-[11px] font-semibold">Click any item to inspect &amp; approve</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {pending_hitl_actions.slice(0, 8).map((act) => (
                  <button
                    key={act.action_id}
                    type="button"
                    onClick={() =>
                      setInspector({
                        open: true,
                        mode:
                          act.entity_type === 'rack'
                            ? 'rack'
                            : act.entity_type === 'incident'
                            ? 'incident'
                            : 'node',
                        entityId:
                          act.entity_type === 'incident'
                            ? String(act.proposed_payload_json?.node_id || act.entity_id)
                            : act.entity_id,
                        incidentId: act.entity_type === 'incident' ? act.entity_id : null,
                      })
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-bold text-slate-800 transition hover:border-amber-500 dark:border-amber-800 dark:bg-slate-900 dark:text-slate-200"
                  >
                    <Lock className="h-3 w-3 text-amber-600" />
                    <span>{act.entity_id}</span>
                    <span className="text-emerald-600 dark:text-emerald-400">
                      {act.gpu_hours_saved.toFixed(1)}h
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Active Quarantines / Holds Quick Summary */}
          {active_quarantines.length > 0 && (
            <div className="card-surface border-rose-200 bg-rose-50/70 p-3 dark:border-rose-900/60 dark:bg-rose-950/30">
              <div className="mb-1.5 flex items-center justify-between text-xs font-bold text-rose-800 dark:text-rose-300">
                <span className="flex items-center gap-1.5">
                  <Lock className="h-3.5 w-3.5" />
                  Active Quarantine &amp; Cluster-Hold Queue ({active_quarantines.length})
                </span>
                <Link to="/agents/test-orchestration" className="underline">
                  Manage in Launchpad →
                </Link>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {active_quarantines.slice(0, 6).map((q) => (
                  <span
                    key={q.node_id}
                    className={`rounded-lg px-2 py-0.5 text-[11px] font-bold ${
                      q.status === 'QUARANTINED'
                        ? 'bg-rose-600 text-white'
                        : 'bg-amber-200 text-amber-950 dark:bg-amber-900 dark:text-amber-100'
                    }`}
                  >
                    {q.node_id} ({q.status === 'QUARANTINED' ? 'Quarantined' : 'Held'})
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Right: Autonomous Story Feed */}
        <div className="card-surface p-5 lg:col-span-6">
          <div className="mb-4 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Bot className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
              <div>
                <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
                  {viewMode === 'simple'
                    ? 'What the AI Agents Just Did'
                    : 'Autonomous Supervisor Decision Stream'}
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Live decisions streamed automatically — zero manual clicks needed
                </p>
              </div>
            </div>
            <Activity className="h-4 w-4 text-emerald-500 animate-pulse" />
          </div>

          <div
            data-testid="live-decision-feed"
            className="max-h-[540px] space-y-3 overflow-y-auto pr-1"
          >
            {recent_decisions.slice(0, 12).map((dec) => (
              <NarrativeCard key={dec.id} decision={dec} />
            ))}
          </div>
        </div>
      </div>

      <TileInspectorDrawer
        open={inspector.open}
        mode={inspector.mode}
        entityId={inspector.entityId}
        incidentId={inspector.incidentId}
        onClose={() => setInspector((prev) => ({ ...prev, open: false }))}
      />

      <IncidentStoryDrawer
        open={storyDrawer.open}
        entityId={storyDrawer.entityId}
        onClose={() => setStoryDrawer((prev) => ({ ...prev, open: false }))}
        onInspectRawTelemetry={(eid) => {
          setStoryDrawer({ open: false, entityId: null });
          setInspector({ open: true, mode: 'node', entityId: eid, incidentId: null });
        }}
      />
    </div>
  );
};
