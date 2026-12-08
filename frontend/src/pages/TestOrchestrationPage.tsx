import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Lock,
  RefreshCw,
  Rocket,
  Sparkles,
  Unlock,
} from 'lucide-react';
import { InfoTooltip } from '../components/InfoTooltip';
import { LaunchpadInspectorDrawer } from '../components/LaunchpadInspectorDrawer';
import { TelemetryHeatmap } from '../components/TelemetryHeatmap';
import { useAppSettings } from '../context/AppSettingsContext';
import { useAuth } from '../context/AuthContext';
import { useLiveOps } from '../context/LiveOpsContext';
import {
  QuarantineAIReviewResponse,
  QuarantineRecord,
  TestOrchestrationResult,
} from '../types/api';
import { apiFetch } from '../utils/apiClient';
import {
  LAUNCHPAD_HEATMAP_CATEGORIES,
  mapLaunchpadClusterToTile,
  mapLaunchpadRunToTile,
} from '../utils/heatmapMappers';

interface TestOrchestrationResponse {
  tick_id: number;
  sim_timestamp_utc: string;
  generation_specs: Record<string, { nccl_target_busbw_gbps: number; target_sla_hours: number }>;
  total_runs_in_tick: number;
  passed_runs: number;
  failed_runs: number;
  auto_retried_runs: number;
  runs: TestOrchestrationResult[];
  triage_queue: QuarantineRecord[];
}

export const TestOrchestrationPage: React.FC = () => {
  const { viewMode } = useAppSettings();
  const { user } = useAuth();
  const { lastUpdatedAt, refreshOverview } = useLiveOps();

  const [data, setData] = useState<TestOrchestrationResponse | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string>('');
  const [releasingId, setReleasingId] = useState<string | null>(null);
  const [reviewingId, setReviewingId] = useState<string | null>(null);
  const [aiReviews, setAiReviews] = useState<Record<string, QuarantineAIReviewResponse>>({});
  const [heatmapScope, setHeatmapScope] = useState<'clusters' | 'nodes'>('clusters');
  const [heatmapCategory, setHeatmapCategory] = useState<string>('checks');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerMode, setDrawerMode] = useState<'cluster' | 'node'>('cluster');
  const [drawerClusterId, setDrawerClusterId] = useState<string | null>(null);

  const loadData = () => {
    apiFetch<TestOrchestrationResponse>('/api/agents/test-orchestration')
      .then((res) => {
        setData(res);
        if (res.runs.length > 0 && !res.runs.some((r) => r.run_id === selectedRunId)) {
          setSelectedRunId(res.runs[0].run_id);
        }
      })
      .catch(() => {});
  };

  useEffect(() => {
    loadData();
  }, [lastUpdatedAt]);

  const handleRelease = async (nodeId: string) => {
    setReleasingId(nodeId);
    try {
      await apiFetch(`/api/quarantines/${nodeId}/release`, { method: 'POST' });
      loadData();
      await refreshOverview();
    } finally {
      setReleasingId(null);
    }
  };

  const handleAiReview = async (nodeId: string) => {
    setReviewingId(nodeId);
    try {
      const res = await apiFetch<QuarantineAIReviewResponse>(
        `/api/quarantines/${nodeId}/ai-review`,
        { method: 'POST' }
      );
      setAiReviews((prev) => ({ ...prev, [nodeId]: res }));
    } finally {
      setReviewingId(null);
    }
  };

  if (!data) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-emerald-600 border-t-transparent" />
      </div>
    );
  }

  const selected = data.runs.find((r) => r.run_id === selectedRunId) ?? data.runs[0];
  const slaPct = selected
    ? Math.min(100, Math.round((selected.elapsed_bringup_hours / selected.target_sla_hours) * 100))
    : 0;
  const canRelease = user?.role === 'operator' || user?.role === 'admin';

  const triageByNode: Record<string, QuarantineRecord> = {};
  for (const q of data.triage_queue) {
    triageByNode[q.node_id] = q;
  }

  const runsByCluster: Record<string, TestOrchestrationResult[]> = {};
  for (const r of data.runs) {
    if (!runsByCluster[r.cluster_id]) runsByCluster[r.cluster_id] = [];
    runsByCluster[r.cluster_id].push(r);
  }
  const clusterIds = Object.keys(runsByCluster).sort();

  const sortedRunsByNode = [...data.runs].sort((a, b) => a.node_id.localeCompare(b.node_id));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-extrabold text-slate-900 dark:text-white">
            <Rocket className="h-6 w-6 text-emerald-600 dark:text-emerald-400" />
            {viewMode === 'simple'
              ? 'Cluster Launchpad (6-Step Pre-Flight Test)'
              : 'Agent 3 • Day-1 Bring-Up Orchestrator & Quarantine Gate'}
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {viewMode === 'simple'
              ? 'Tests every new GPU server step-by-step before AI customers use it, retries small hiccups, and locks repeat offenders.'
              : `Tick #${data.tick_id} • H100/H200 Target: 450 Gbps | GB200 Target: 800 Gbps | IB Fabric 100% Mandatory`}
          </p>
        </div>

        <div className="flex items-center gap-3 text-xs font-bold">
          <span className="rounded-xl bg-emerald-100 px-3 py-1.5 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
            {data.passed_runs} Passed
          </span>
          <span className="rounded-xl bg-rose-100 px-3 py-1.5 text-rose-800 dark:bg-rose-950 dark:text-rose-300">
            {data.failed_runs} Blocked
          </span>
          <span className="rounded-xl bg-indigo-100 px-3 py-1.5 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">
            {data.auto_retried_runs} Auto-Retried
          </span>
        </div>
      </div>

      {/* Cluster & Node Bring-Up Heatmap */}
      <TelemetryHeatmap
        title={
          heatmapScope === 'clusters'
            ? 'Cluster Bring-Up Readiness Heatmap (10 Clusters)'
            : 'Node Bring-Up Checks Heatmap (N001–N050)'
        }
        subtitle="Click any cluster or node tile to inspect which of the 6 pre-flight checks passed, cluster info, and quarantine controls."
        variant={heatmapScope === 'clusters' ? 'rack' : 'node'}
        items={
          heatmapScope === 'clusters'
            ? clusterIds.map((cid) =>
                mapLaunchpadClusterToTile(cid, runsByCluster[cid], triageByNode, heatmapCategory)
              )
            : sortedRunsByNode.map((r) =>
                mapLaunchpadRunToTile(r, triageByNode, heatmapCategory)
              )
        }
        categories={LAUNCHPAD_HEATMAP_CATEGORIES}
        activeCategory={heatmapCategory}
        onCategoryChange={setHeatmapCategory}
        selectedId={
          heatmapScope === 'clusters'
            ? drawerOpen && drawerMode === 'cluster'
              ? drawerClusterId
              : selected?.cluster_id
            : selected?.node_id
        }
        onSelectTile={(tile) => {
          if (heatmapScope === 'clusters') {
            const cRuns = runsByCluster[tile.id] ?? [];
            if (cRuns.length > 0) setSelectedRunId(cRuns[0].run_id);
            setDrawerMode('cluster');
            setDrawerClusterId(tile.id);
            setDrawerOpen(true);
          } else {
            const match = data.runs.find((r) => r.node_id === tile.id);
            if (match) {
              setSelectedRunId(match.run_id);
              setDrawerClusterId(match.cluster_id);
            }
            setDrawerMode('node');
            setDrawerOpen(true);
          }
        }}
        headerRightSlot={
          <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-bold dark:border-slate-700 dark:bg-slate-800">
            <button
              type="button"
              onClick={() => setHeatmapScope('clusters')}
              className={`rounded-lg px-2.5 py-1 transition ${
                heatmapScope === 'clusters'
                  ? 'bg-white text-emerald-600 shadow-sm dark:bg-slate-900 dark:text-emerald-300'
                  : 'text-slate-600 dark:text-slate-300'
              }`}
            >
              10 Clusters
            </button>
            <button
              type="button"
              onClick={() => setHeatmapScope('nodes')}
              className={`rounded-lg px-2.5 py-1 transition ${
                heatmapScope === 'nodes'
                  ? 'bg-white text-emerald-600 shadow-sm dark:bg-slate-900 dark:text-emerald-300'
                  : 'text-slate-600 dark:text-slate-300'
              }`}
            >
              50 Nodes
            </button>
          </div>
        }
      />

      {/* Visual Step-by-Step Assembly Line Pipeline */}
      {selected && (
        <div className="card-surface p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
                {selected.run_id} • {selected.cluster_id} ({selected.node_id} • {selected.gpu_model})
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {selected.narrative.plain_title}
              </p>
            </div>
            <span
              className={`rounded-full px-3 py-1 text-xs font-bold ${
                selected.predicted_cluster_verdict === 'PASS'
                  ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                  : 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
              }`}
            >
              {selected.handoff_gate_status}
            </span>
          </div>

          <div className="grid gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
            {selected.stages.map((st, idx) => {
              const cls =
                st.status === 'PASSED'
                  ? 'border-emerald-300 bg-emerald-50/70 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200'
                  : st.status === 'RETRIED_PASSED'
                  ? 'border-indigo-300 bg-indigo-50/70 text-indigo-900 dark:border-indigo-800 dark:bg-indigo-950/40 dark:text-indigo-200'
                  : 'border-rose-300 bg-rose-50/70 text-rose-900 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200';
              return (
                <div key={st.stage_id} className={`rounded-xl border p-3 text-xs ${cls}`}>
                  <div className="mb-1 flex items-center justify-between font-bold">
                    <span>
                      {idx + 1}. {viewMode === 'simple' ? st.label_simple : st.label_architect}
                    </span>
                    {st.status === 'PASSED' || st.status === 'RETRIED_PASSED' ? (
                      <CheckCircle2 className="h-4 w-4 shrink-0" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 shrink-0" />
                    )}
                  </div>
                  <div className="text-[11px] opacity-85">{st.detail}</div>
                </div>
              );
            })}
          </div>

          {/* Live SLA Progress Bar + Key Gate Values */}
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-slate-200 p-3.5 dark:border-slate-800">
              <div className="mb-1.5 flex items-center justify-between text-xs font-bold">
                <span className="flex items-center gap-1.5">
                  <Clock className="h-3.5 w-3.5 text-indigo-500" />
                  Launch SLA Timer ({selected.sla_status})
                </span>
                <span>
                  {selected.elapsed_bringup_hours}h / {selected.target_sla_hours}h target
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                <div
                  className={`h-full rounded-full ${
                    selected.sla_status === 'BREACHED'
                      ? 'bg-rose-500'
                      : selected.sla_status === 'AT_RISK'
                      ? 'bg-amber-500'
                      : 'bg-emerald-500'
                  }`}
                  style={{ width: `${slaPct}%` }}
                />
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2 text-xs">
              <div className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                <div className="flex items-center text-[10px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Speed' : 'NCCL %'}
                  <InfoTooltip metricKey="nccl_busbw" />
                </div>
                <div className="mt-0.5 text-sm font-extrabold">
                  {selected.nccl_efficiency_pct.toFixed(1)}%
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                <div className="flex items-center text-[10px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Fiber Health' : 'IB Fabric'}
                  <InfoTooltip metricKey="ib_fabric" />
                </div>
                <div className="mt-0.5 text-sm font-extrabold">
                  {selected.ib_fabric_healthy_pct.toFixed(1)}%
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                <div className="flex items-center text-[10px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Math Glitches' : 'SDC Errors'}
                  <InfoTooltip metricKey="sdc_errors" align="right" />
                </div>
                <div className="mt-0.5 text-sm font-extrabold">{selected.burn_in_sdc_errors}</div>
              </div>
            </div>
          </div>

          <div className="mt-3 rounded-xl bg-slate-50 p-3 text-xs dark:bg-slate-800/70">
            <p className="text-slate-700 dark:text-slate-300">
              {selected.narrative.what_happened}
            </p>
            {viewMode === 'simple' && (
              <p className="mt-1 italic text-emerald-700 dark:text-emerald-300">
                Analogy: {selected.narrative.everyday_analogy}
              </p>
            )}
          </div>
        </div>
      )}

      {/* Split: Recent Bring-Up Runs + Persistent Quarantine & Cluster-Held Triage Board */}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="card-surface p-4 lg:col-span-6">
          <h2 className="mb-3 text-sm font-extrabold text-slate-900 dark:text-white">
            Live Bring-Up Runs (Click to Inspect 6-Step Pipeline)
          </h2>
          <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
            {data.runs.map((r) => (
              <button
                key={r.run_id}
                type="button"
                onClick={() => setSelectedRunId(r.run_id)}
                className={`flex w-full items-center justify-between rounded-xl border p-3 text-left text-xs transition ${
                  r.run_id === selected?.run_id
                    ? 'border-emerald-500 bg-emerald-50/60 dark:bg-emerald-950/30'
                    : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/60'
                }`}
              >
                <div>
                  <div className="flex items-center gap-2 font-bold">
                    <span>{r.run_id}</span>
                    <span className="text-slate-500">• {r.node_id}</span>
                    {r.auto_retried && (
                      <span className="inline-flex items-center gap-1 rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                        <RefreshCw className="h-2.5 w-2.5" /> Retry #{r.retry_count}
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-500">
                    {r.cluster_id} • NCCL {r.nccl_efficiency_pct.toFixed(1)}% • IB{' '}
                    {r.ib_fabric_healthy_pct.toFixed(1)}% • SDC {r.burn_in_sdc_errors}
                  </div>
                </div>
                <span
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                    r.predicted_cluster_verdict === 'PASS'
                      ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
                      : 'bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300'
                  }`}
                >
                  {r.predicted_cluster_verdict}
                </span>
              </button>
            ))}
          </div>
        </div>

        {/* Failed-Node Triage Board (Quarantined + Cluster-Held) */}
        <div className="card-surface p-4 lg:col-span-6">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-extrabold text-slate-900 dark:text-white">
              <Lock className="h-4 w-4 text-rose-500" />
              Persistent Quarantine &amp; Cluster-Held Triage Board ({data.triage_queue.length})
            </h2>
          </div>
          <div className="max-h-[420px] space-y-2.5 overflow-y-auto pr-1">
            {data.triage_queue.map((q) => (
              <div
                key={q.node_id}
                className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-slate-800 dark:bg-slate-800/50"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="font-extrabold text-slate-900 dark:text-white">
                      {q.node_id}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        q.status === 'QUARANTINED'
                          ? 'bg-rose-600 text-white'
                          : 'bg-amber-200 text-amber-950 dark:bg-amber-900 dark:text-amber-100'
                      }`}
                    >
                      {q.status}
                    </span>
                    <span className="text-[11px] text-slate-500">
                      Streak: {q.failure_streak} • Total fails: {q.total_failures}
                    </span>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={reviewingId === q.node_id}
                      onClick={() => handleAiReview(q.node_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300"
                    >
                      <Sparkles className="h-3 w-3" />
                      {reviewingId === q.node_id ? 'Checking...' : 'AI Check'}
                    </button>
                    {canRelease && (
                      <button
                        type="button"
                        disabled={releasingId === q.node_id}
                        onClick={() => handleRelease(q.node_id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-bold text-slate-700 hover:bg-emerald-50 hover:text-emerald-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                      >
                        <Unlock className="h-3 w-3" />
                        {releasingId === q.node_id ? 'Clearing...' : 'Clear Hold'}
                      </button>
                    )}
                  </div>
                </div>
                <p className="mt-1 text-slate-700 dark:text-slate-300">
                  {viewMode === 'simple' ? q.plain_explanation : q.reason}
                </p>
                {aiReviews[q.node_id] && (
                  <div className="mt-2 rounded-lg border border-indigo-200 bg-indigo-50/70 p-2.5 text-[11px] dark:border-indigo-900 dark:bg-indigo-950/40">
                    <div className="mb-1 flex items-center justify-between font-bold text-indigo-800 dark:text-indigo-200">
                      <span>AI Pre-Release Verification</span>
                      <span className="text-[10px] opacity-80">
                        {aiReviews[q.node_id].used_llm
                          ? `${aiReviews[q.node_id].provider} (${aiReviews[q.node_id].model})`
                          : 'Deterministic Checklist'}
                      </span>
                    </div>
                    <p className="mb-1 text-slate-700 dark:text-slate-300">
                      {aiReviews[q.node_id].summary}
                    </p>
                    <ul className="list-disc space-y-0.5 pl-4 text-slate-600 dark:text-slate-300">
                      {aiReviews[q.node_id].verification_checklist.map((item, i) => (
                        <li key={i}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ))}
            {data.triage_queue.length === 0 && (
              <p className="text-xs text-slate-500">
                Zero nodes currently quarantined or held — fleet launch gates are clear!
              </p>
            )}
          </div>
        </div>
      </div>

      <LaunchpadInspectorDrawer
        open={drawerOpen}
        mode={drawerMode}
        clusterId={drawerClusterId}
        run={selected ?? null}
        clusterRuns={drawerClusterId ? runsByCluster[drawerClusterId] ?? [] : []}
        triageByNode={triageByNode}
        canRelease={canRelease}
        releasingId={releasingId}
        reviewingId={reviewingId}
        aiReviews={aiReviews}
        onClose={() => setDrawerOpen(false)}
        onSelectNode={(r) => {
          setSelectedRunId(r.run_id);
          setDrawerClusterId(r.cluster_id);
          setDrawerMode('node');
        }}
        onAiReview={handleAiReview}
        onRelease={handleRelease}
      />
    </div>
  );
};
