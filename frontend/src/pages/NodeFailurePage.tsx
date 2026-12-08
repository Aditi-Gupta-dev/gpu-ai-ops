import React, { useEffect, useState } from 'react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { AlertCircle, CalendarClock, CheckCircle2, Cpu, ShieldAlert } from 'lucide-react';
import { IncidentStoryDrawer } from '../components/IncidentStoryDrawer';
import { InfoTooltip } from '../components/InfoTooltip';
import { SelfLearningMLPanel } from '../components/SelfLearningMLPanel';
import { TelemetryHeatmap } from '../components/TelemetryHeatmap';
import { TileInspectorDrawer } from '../components/TileInspectorDrawer';
import { useAppSettings } from '../context/AppSettingsContext';
import { useLiveOps } from '../context/LiveOpsContext';
import { NodeFailureScoreResult } from '../types/api';
import { apiFetch } from '../utils/apiClient';
import { mapNodeScoreToTile, NODE_HEATMAP_CATEGORIES } from '../utils/heatmapMappers';
import { XID_PLAIN_ENGLISH } from '../utils/plainEnglish';

interface NodeFailureResponse {
  tick_id: number;
  sim_timestamp_utc: string;
  total_nodes: number;
  critical_count: number;
  warning_72h_count: number;
  healthy_count: number;
  nodes: NodeFailureScoreResult[];
}

interface NodeHistoryPoint {
  timestamp_utc: string;
  gpu_temp_c: number;
  gpu_power_w: number;
  hbm_remapped_rows: number;
  pcie_replay_per_min: number;
  nvlink_crc_flit_errors: number;
  ib_symbol_errors_15m: number;
  xid_error_code: number;
}

export const NodeFailurePage: React.FC = () => {
  const { viewMode } = useAppSettings();
  const { lastUpdatedAt } = useLiveOps();

  const [data, setData] = useState<NodeFailureResponse | null>(null);
  const [filterMode, setFilterMode] = useState<'all' | 'at_risk' | 'healthy'>('all');
  const [selectedNodeId, setSelectedNodeId] = useState<string>('cw-node-001');
  const [history, setHistory] = useState<NodeHistoryPoint[]>([]);
  const [heatmapCategory, setHeatmapCategory] = useState<string>('risk');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [storyOpen, setStoryOpen] = useState(false);
  const [storyEntityId, setStoryEntityId] = useState<string | null>(null);

  const reloadNodeFailure = () => {
    apiFetch<NodeFailureResponse>('/api/agents/node-failure')
      .then((res) => {
        setData(res);
        if (res.nodes.length > 0 && !res.nodes.some((n) => n.node_id === selectedNodeId)) {
          setSelectedNodeId(res.nodes[0].node_id);
        }
      })
      .catch(() => {});
  };

  useEffect(() => {
    reloadNodeFailure();
  }, [lastUpdatedAt, selectedNodeId]);

  useEffect(() => {
    if (!selectedNodeId) return;
    apiFetch<{ node_id: string; points: NodeHistoryPoint[] }>(
      `/api/agents/node-failure/history/${selectedNodeId}`
    )
      .then((res) => setHistory(res.points))
      .catch(() => {});
  }, [selectedNodeId, lastUpdatedAt]);

  if (!data) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-indigo-600 border-t-transparent" />
      </div>
    );
  }

  const filteredNodes = data.nodes.filter((n) => {
    if (filterMode === 'at_risk') return n.severity !== 'OK' || n.predicted_failure_within_72h === 1;
    if (filterMode === 'healthy') return n.severity === 'OK' && n.predicted_failure_within_72h === 0;
    return true;
  });

  const selected = data.nodes.find((n) => n.node_id === selectedNodeId) ?? data.nodes[0];
  const xidCode = Number(selected?.raw_telemetry.xid_error_code ?? 0);
  const xidDesc = XID_PLAIN_ENGLISH[xidCode] ?? {
    simple: `Chip code ${xidCode}`,
    architect: `Xid ${xidCode}`,
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-extrabold text-slate-900 dark:text-white">
            <Cpu className="h-6 w-6 text-indigo-600 dark:text-indigo-400" />
            {viewMode === 'simple'
              ? 'Health Watchdog (72-Hour Early Warning)'
              : 'Agent 1 • Node Failure Predictor & Guardrails'}
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {viewMode === 'simple'
              ? 'Spots tired or faulty GPU chips days before they crash and picks quiet repair times around active AI jobs.'
              : `Tick #${data.tick_id} • ${data.sim_timestamp_utc} • LightGBM+XGBoost ensemble + deterministic XID/HBM/PCIe/IB guardrails`}
          </p>
        </div>

        <div className="flex rounded-xl border border-slate-200 bg-white p-1 text-xs font-bold dark:border-slate-700 dark:bg-slate-900">
          {(
            [
              ['all', `All GPUs (${data.total_nodes})`],
              ['at_risk', `At-Risk (${data.warning_72h_count})`],
              ['healthy', `Healthy (${data.healthy_count})`],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setFilterMode(key)}
              className={`rounded-lg px-3 py-1.5 transition ${
                filterMode === key
                  ? 'bg-indigo-600 text-white'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Compute Capacity & Risk Summary */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="card-surface p-3.5">
          <div className="flex items-center justify-between text-[11px] font-bold text-slate-500">
            <span>Active GPUs at Risk</span>
            <Cpu className="h-3.5 w-3.5 text-amber-500" />
          </div>
          <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">
            {data.nodes
              .filter((n) => n.severity !== 'OK')
              .reduce((acc, n) => acc + (n.active_gpu_count ?? 8), 0)}{' '}
            GPUs
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">GPU-Hours Exposed</div>
          <div className="mt-1 text-xl font-black text-indigo-600 dark:text-indigo-400">
            {data.nodes.reduce((acc, n) => acc + (n.gpu_hours_at_risk ?? 0), 0).toFixed(1)}h
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Pending HITL Drains</div>
          <div className="mt-1 text-xl font-black text-rose-600 dark:text-rose-400">
            {data.nodes.filter((n) => n.hitl_lock_state === 'PENDING_HITL').length}
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Drained / Protected Nodes</div>
          <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
            {data.nodes.filter((n) => n.hitl_lock_state === 'CORDONED_DRAINED').length}
          </div>
        </div>
      </div>

      {/* Dedicated Agent 1 Node Heatmap (N001-N050) */}
      <TelemetryHeatmap
        title="Predictive Node Failure Heatmap (N001–N050)"
        subtitle="Click any node tile to inspect telemetry history, plain-language AI diagnosis, GPU-hours at risk, and approve HITL Cordon & Drain."
        variant="node"
        items={data.nodes.map((n) => mapNodeScoreToTile(n, heatmapCategory))}
        categories={NODE_HEATMAP_CATEGORIES}
        activeCategory={heatmapCategory}
        onCategoryChange={setHeatmapCategory}
        selectedId={storyOpen ? storyEntityId : selectedNodeId}
        onSelectTile={(tile) => {
          setSelectedNodeId(tile.id);
          if (tile.lifecycleStage) {
            setDrawerOpen(false);
            setStoryEntityId(tile.id);
            setStoryOpen(true);
          } else {
            setStoryOpen(false);
            setDrawerOpen(true);
          }
        }}
      />

      {/* 72-Hour Early Warning Forecast Cards */}
      <div className="grid gap-4 md:grid-cols-3">
        {data.nodes
          .filter((n) => n.predicted_failure_within_72h === 1 || n.severity !== 'OK')
          .slice(0, 3)
          .map((n) => (
            <button
              key={n.node_id}
              type="button"
              onClick={() => setSelectedNodeId(n.node_id)}
              className="card-surface p-4 text-left transition hover:border-indigo-400"
            >
              <div className="mb-2 flex items-center justify-between">
                <span className="text-sm font-extrabold text-slate-900 dark:text-white">
                  {n.node_id}
                </span>
                <span
                  className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                    n.severity === 'CRITICAL'
                      ? 'bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300'
                      : 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                  }`}
                >
                  {Math.round(n.future_72h_fault_prob * 100)}% 72h Risk
                </span>
              </div>
              <p className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                {n.narrative.plain_title}
              </p>
              <p className="mt-1 line-clamp-2 text-[11px] text-slate-500 dark:text-slate-400">
                {n.repair_window.plain_explanation}
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] font-bold">
                {n.is_lemon_batch && (
                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                    Lemon Batch ({n.part_age_days}d old)
                  </span>
                )}
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  {n.repair_window.disruption_risk}
                </span>
              </div>
            </button>
          ))}
      </div>

      {/* Split View: Per-GPU Profiles Table + Selected GPU Deep Dive & Charts */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Node List (Healthy + At-Risk) */}
        <div className="card-surface p-4 lg:col-span-5">
          <h2 className="mb-3 text-sm font-extrabold text-slate-900 dark:text-white">
            Per-GPU Health Profiles (Click any row)
          </h2>
          <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1">
            {filteredNodes.map((n) => {
              const isSel = n.node_id === selected.node_id;
              return (
                <button
                  key={n.node_id}
                  type="button"
                  onClick={() => setSelectedNodeId(n.node_id)}
                  className={`flex w-full items-center justify-between rounded-xl border p-3 text-left text-xs transition ${
                    isSel
                      ? 'border-indigo-500 bg-indigo-50/70 dark:border-indigo-500 dark:bg-indigo-950/40'
                      : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/60'
                  }`}
                >
                  <div>
                    <div className="flex items-center gap-2 font-bold">
                      <span>{n.node_id}</span>
                      <span className="text-[11px] font-normal text-slate-500">{n.gpu_model}</span>
                      {n.is_lemon_batch && (
                        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                          LEMON
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                      Job: {n.active_job_id} • Age: {n.part_age_days}d • Repairs:{' '}
                      {n.prior_repair_count}
                    </div>
                  </div>
                  <div className="text-right">
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${
                        n.severity === 'CRITICAL'
                          ? 'bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300'
                          : n.severity === 'WARNING'
                          ? 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                          : 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
                      }`}
                    >
                      {n.severity === 'OK' ? (
                        <CheckCircle2 className="h-3 w-3" />
                      ) : (
                        <AlertCircle className="h-3 w-3" />
                      )}
                      {Math.round(n.future_72h_fault_prob * 100)}%
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Selected Node Deep Dive + Charts */}
        <div className="space-y-4 lg:col-span-7">
          <div className="card-surface p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
                  {selected.node_id} ({selected.gpu_id})
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {selected.gpu_model} • Batch {selected.manufacturing_batch_id} ({selected.part_age_days}{' '}
                  days old, {selected.prior_repair_count} prior repairs)
                </p>
              </div>
              <span className="rounded-xl bg-slate-100 px-3 py-1.5 text-xs font-bold text-slate-800 dark:bg-slate-800 dark:text-slate-200">
                {selected.recommended_action}
              </span>
            </div>

            <div className="mb-4 rounded-xl bg-slate-50 p-3.5 text-xs dark:bg-slate-800/70">
              <div className="font-bold text-slate-900 dark:text-white">
                {selected.narrative.plain_title}
              </div>
              <p className="mt-1 text-slate-700 dark:text-slate-300">
                {selected.narrative.what_happened}
              </p>
              {viewMode === 'simple' && (
                <p className="mt-1.5 italic text-indigo-700 dark:text-indigo-300">
                  Analogy: {selected.narrative.everyday_analogy}
                </p>
              )}
            </div>

            {/* Key Metrics Grid with ? Tooltips */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="flex items-center text-[11px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? '3-Day Risk' : '72h Prob'}
                  <InfoTooltip metricKey="future_72h_risk" />
                </div>
                <div className="mt-1 text-lg font-extrabold">
                  {(selected.future_72h_fault_prob * 100).toFixed(1)}%
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="flex items-center text-[11px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Spare Memory' : 'HBM Remapped'}
                  <InfoTooltip metricKey="hbm_remapped_rows" />
                </div>
                <div className="mt-1 text-lg font-extrabold">
                  {selected.raw_telemetry.hbm_remapped_rows} / 512
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="flex items-center text-[11px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Retry Storms' : 'PCIe Replay/m'}
                  <InfoTooltip metricKey="pcie_replay" />
                </div>
                <div className="mt-1 text-lg font-extrabold">
                  {Number(selected.raw_telemetry.pcie_replay_per_min).toFixed(2)}/m
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="flex items-center text-[11px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Chip Alert' : 'XID Code'}
                  <InfoTooltip metricKey="xid_error" align="right" />
                </div>
                <div className="mt-1 text-sm font-extrabold">
                  {viewMode === 'simple' ? xidDesc.simple : xidDesc.architect}
                </div>
              </div>
            </div>

            {/* Repair Window Card */}
            <div className="mt-4 flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50/60 p-3.5 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/30">
              <CalendarClock className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600 dark:text-emerald-400" />
              <div>
                <div className="font-bold text-emerald-900 dark:text-emerald-200">
                  Auto-Scheduled Repair Window ({selected.repair_window.disruption_risk})
                </div>
                <p className="mt-0.5 text-slate-700 dark:text-slate-300">
                  {selected.repair_window.plain_explanation}
                </p>
                {selected.repair_window.recommended_window_start_utc && (
                  <div className="mt-1 font-mono text-[11px] text-slate-600 dark:text-slate-400">
                    Slot: {selected.repair_window.recommended_window_start_utc} →{' '}
                    {selected.repair_window.recommended_window_end_utc}
                  </div>
                )}
              </div>
            </div>

            {selected.guardrail_triggered && (
              <div className="mt-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <span className="font-bold">Hard Safety Guardrail Triggered: </span>
                  {selected.guardrail_reasons.join(' • ')}
                </div>
              </div>
            )}
          </div>

          {/* Degradation Trend Chart */}
          <div className="card-surface p-5">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="flex items-center text-sm font-extrabold text-slate-900 dark:text-white">
                {viewMode === 'simple'
                  ? `Degradation History for ${selected.node_id}`
                  : `Rolling HBM Remaps & PCIe Replay Velocity (${selected.node_id})`}
                <InfoTooltip metricKey="hbm_remapped_rows" />
              </h3>
              <span className="text-[11px] text-slate-500">Last {history.length} 6h intervals</span>
            </div>
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={history}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#94a3b8" opacity={0.2} />
                  <XAxis
                    dataKey="timestamp_utc"
                    tickFormatter={(v) => String(v).slice(5, 16)}
                    tick={{ fontSize: 10 }}
                  />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Area
                    type="monotone"
                    dataKey="hbm_remapped_rows"
                    name={viewMode === 'simple' ? 'Spare Memory Rows Used' : 'hbm_remapped_rows'}
                    stroke="#6366f1"
                    fill="#6366f1"
                    fillOpacity={0.2}
                  />
                  <Area
                    type="monotone"
                    dataKey="pcie_replay_per_min"
                    name={viewMode === 'simple' ? 'Retry Storms / min' : 'pcie_replay_per_min'}
                    stroke="#f43f5e"
                    fill="#f43f5e"
                    fillOpacity={0.15}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>
      </div>

      <SelfLearningMLPanel />

      <TileInspectorDrawer
        open={drawerOpen}
        mode="node"
        entityId={selectedNodeId}
        onClose={() => setDrawerOpen(false)}
        onActionUpdated={reloadNodeFailure}
      />

      <IncidentStoryDrawer
        open={storyOpen}
        entityId={storyEntityId}
        onClose={() => {
          setStoryOpen(false);
          reloadNodeFailure();
        }}
        onInspectRawTelemetry={(eid) => {
          setStoryOpen(false);
          setSelectedNodeId(eid);
          setDrawerOpen(true);
        }}
      />
    </div>
  );
};
