import React from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Lock,
  RefreshCw,
  Server,
  Sparkles,
  Unlock,
  X,
} from 'lucide-react';
import { useAppSettings } from '../context/AppSettingsContext';
import {
  QuarantineAIReviewResponse,
  QuarantineRecord,
  TestOrchestrationResult,
} from '../types/api';

interface LaunchpadInspectorDrawerProps {
  open: boolean;
  mode: 'cluster' | 'node';
  clusterId: string | null;
  run: TestOrchestrationResult | null;
  clusterRuns: TestOrchestrationResult[];
  triageByNode: Record<string, QuarantineRecord>;
  canRelease: boolean;
  releasingId: string | null;
  reviewingId: string | null;
  aiReviews: Record<string, QuarantineAIReviewResponse>;
  onClose: () => void;
  onSelectNode: (run: TestOrchestrationResult) => void;
  onAiReview: (nodeId: string) => void;
  onRelease: (nodeId: string) => void;
}

export const LaunchpadInspectorDrawer: React.FC<LaunchpadInspectorDrawerProps> = ({
  open,
  mode,
  clusterId,
  run,
  clusterRuns,
  triageByNode,
  canRelease,
  releasingId,
  reviewingId,
  aiReviews,
  onClose,
  onSelectNode,
  onAiReview,
  onRelease,
}) => {
  const { viewMode } = useAppSettings();

  if (!open) return null;
  if (mode === 'node' && !run) return null;
  if (mode === 'cluster' && !clusterId) return null;

  const qRecord = run ? triageByNode[run.node_id] : undefined;
  const aiReview = run ? aiReviews[run.node_id] : undefined;

  // Aggregate per-stage pass counts across the cluster
  const stageSummaries =
    clusterRuns.length > 0
      ? clusterRuns[0].stages.map((st, idx) => {
          const passed = clusterRuns.filter((r) => {
            const s = r.stages[idx];
            return s && (s.status === 'PASSED' || s.status === 'RETRIED_PASSED');
          }).length;
          return {
            stage_id: st.stage_id,
            label: viewMode === 'simple' ? st.label_simple : st.label_architect,
            passed,
            total: clusterRuns.length,
          };
        })
      : [];

  const clusterPassedNodes = clusterRuns.filter((r) => r.predicted_cluster_verdict === 'PASS').length;
  const clusterTotalGpus = clusterRuns.reduce((acc, r) => acc + r.total_gpus_tested, 0);
  const clusterAvgNccl =
    clusterRuns.length > 0
      ? clusterRuns.reduce((acc, r) => acc + r.nccl_efficiency_pct, 0) / clusterRuns.length
      : 0;
  const clusterAvgIb =
    clusterRuns.length > 0
      ? clusterRuns.reduce((acc, r) => acc + r.ib_fabric_healthy_pct, 0) / clusterRuns.length
      : 0;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-xl flex-col border-l border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <div>
            <div className="flex items-center gap-2">
              <Server className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
              <span className="text-lg font-black text-slate-900 dark:text-white">
                {mode === 'cluster' ? clusterId : `${run!.node_id} (${run!.cluster_id})`}
              </span>
              {mode === 'node' && run && (
                <span
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                    run.predicted_cluster_verdict === 'PASS'
                      ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
                      : 'bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300'
                  }`}
                >
                  {run.handoff_gate_status}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {mode === 'cluster'
                ? `Cluster Bring-Up Summary • ${clusterRuns.length} Nodes • ${clusterTotalGpus} GPUs Tested`
                : `${run!.run_id} • ${run!.gpu_model} • ${run!.total_gpus_tested} GPUs • ${run!.lifecycle_stage}`}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close launchpad inspector"
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-5 text-xs">
          {mode === 'cluster' ? (
            <>
              {/* Cluster Summary Strip */}
              <div className="grid grid-cols-4 gap-2.5">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                  <div className="text-[11px] text-slate-500">Nodes Ready</div>
                  <div className="mt-1 text-lg font-black text-emerald-600 dark:text-emerald-400">
                    {clusterPassedNodes} / {clusterRuns.length}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                  <div className="text-[11px] text-slate-500">GPUs Tested</div>
                  <div className="mt-1 text-lg font-black text-indigo-600 dark:text-indigo-400">
                    {clusterTotalGpus}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                  <div className="text-[11px] text-slate-500">Avg NCCL</div>
                  <div className="mt-1 text-lg font-black text-cyan-600 dark:text-cyan-400">
                    {clusterAvgNccl.toFixed(1)}%
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                  <div className="text-[11px] text-slate-500">Avg IB Fabric</div>
                  <div className="mt-1 text-lg font-black text-slate-800 dark:text-slate-100">
                    {clusterAvgIb.toFixed(1)}%
                  </div>
                </div>
              </div>

              {/* Cluster 6-Check Matrix */}
              <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                <h3 className="mb-3 font-extrabold text-slate-900 dark:text-white">
                  6-Step Pre-Flight Gate Pass Rates in {clusterId}
                </h3>
                <div className="space-y-2.5">
                  {stageSummaries.map((st, i) => {
                    const pct = Math.round((st.passed / Math.max(1, st.total)) * 100);
                    return (
                      <div key={st.stage_id}>
                        <div className="mb-1 flex items-center justify-between font-semibold">
                          <span>
                            {i + 1}. {st.label}
                          </span>
                          <span className="font-mono">
                            {st.passed} / {st.total} passed ({pct}%)
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                          <div
                            className="h-full rounded-full transition-all"
                            style={{
                              width: `${pct}%`,
                              backgroundColor:
                                pct === 100
                                  ? '#2EC48B'
                                  : pct >= 70
                                  ? '#F8C136'
                                  : pct >= 40
                                  ? '#EC9208'
                                  : '#F9576E',
                            }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Nodes Inside Cluster */}
              <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                <h3 className="mb-2.5 font-extrabold text-slate-900 dark:text-white">
                  Nodes in {clusterId} (Click a node to inspect checks)
                </h3>
                <div className="space-y-2">
                  {clusterRuns.map((r) => {
                    const passed = r.stages.filter(
                      (s) => s.status === 'PASSED' || s.status === 'RETRIED_PASSED'
                    ).length;
                    const q = triageByNode[r.node_id];
                    return (
                      <button
                        key={r.run_id}
                        type="button"
                        onClick={() => onSelectNode(r)}
                        className="flex w-full items-center justify-between rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-left transition hover:border-indigo-400 dark:border-slate-800 dark:bg-slate-800/50"
                      >
                        <div>
                          <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-white">
                            <span>{r.node_id}</span>
                            <span className="text-[11px] font-normal text-slate-500">
                              {r.gpu_model}
                            </span>
                            {q && (
                              <span className="inline-flex items-center gap-1 rounded bg-slate-900 px-1.5 py-0.5 text-[10px] text-white">
                                <Lock className="h-2.5 w-2.5" />
                                {q.status}
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-500">
                            Checks: {passed}/{r.stages.length} • NCCL {r.nccl_efficiency_pct.toFixed(1)}% • IB{' '}
                            {r.ib_fabric_healthy_pct.toFixed(1)}%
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
                    );
                  })}
                </div>
              </div>
            </>
          ) : (
            run && (
              <>
                {/* Cluster & Node Telemetry Summary */}
                <div className="grid grid-cols-3 gap-2.5">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">NCCL BusBW</div>
                    <div className="mt-1 text-lg font-black text-indigo-600 dark:text-indigo-400">
                      {run.nccl_efficiency_pct.toFixed(1)}%
                    </div>
                    <div className="text-[10px] text-slate-500">
                      {run.nccl_allreduce_busbw_gbps.toFixed(0)} / {run.nccl_target_busbw_gbps.toFixed(0)} Gbps
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">IB Fabric Health</div>
                    <div className="mt-1 text-lg font-black text-cyan-600 dark:text-cyan-400">
                      {run.ib_fabric_healthy_pct.toFixed(1)}%
                    </div>
                    <div className="text-[10px] text-slate-500">
                      {run.burn_in_sdc_errors} SDC errors
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="flex items-center gap-1 text-[11px] text-slate-500">
                      <Clock className="h-3 w-3" />
                      <span>Bring-Up SLA</span>
                    </div>
                    <div className="mt-1 text-sm font-black text-slate-800 dark:text-slate-100">
                      {run.elapsed_bringup_hours}h / {run.target_sla_hours}h
                    </div>
                    <div className="text-[10px] font-bold text-slate-500">{run.sla_status}</div>
                  </div>
                </div>

                {/* All 6 Checks Passed / Failed */}
                <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                  <h3 className="mb-3 font-extrabold text-slate-900 dark:text-white">
                    6-Step Pre-Flight Checks ({run.stages.filter((s) => s.status === 'PASSED' || s.status === 'RETRIED_PASSED').length}/
                    {run.stages.length} Passed)
                  </h3>
                  <div className="space-y-2">
                    {run.stages.map((st, idx) => {
                      const ok = st.status === 'PASSED' || st.status === 'RETRIED_PASSED';
                      return (
                        <div
                          key={st.stage_id}
                          className={`flex items-start justify-between gap-3 rounded-xl border p-3 ${
                            ok
                              ? 'border-emerald-200 bg-emerald-50/60 dark:border-emerald-900 dark:bg-emerald-950/30'
                              : 'border-rose-200 bg-rose-50/60 dark:border-rose-900 dark:bg-rose-950/30'
                          }`}
                        >
                          <div>
                            <div className="font-bold text-slate-900 dark:text-white">
                              {idx + 1}. {viewMode === 'simple' ? st.label_simple : st.label_architect}
                            </div>
                            <div className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-300">
                              {st.detail}
                            </div>
                          </div>
                          <span
                            className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              st.status === 'RETRIED_PASSED'
                                ? 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300'
                                : ok
                                ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                                : 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                            }`}
                          >
                            {ok ? (
                              st.status === 'RETRIED_PASSED' ? (
                                <RefreshCw className="h-3 w-3" />
                              ) : (
                                <CheckCircle2 className="h-3 w-3" />
                              )
                            ) : (
                              <AlertTriangle className="h-3 w-3" />
                            )}
                            {st.status}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Cluster & Gate Details */}
                <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-800/40">
                  <div className="font-bold text-slate-900 dark:text-white">
                    Cluster &amp; Orchestration Status ({run.cluster_id})
                  </div>
                  <div className="mt-2 grid grid-cols-2 gap-2 text-[11px]">
                    <div>
                      <span className="text-slate-500">Nodes / GPUs Tested: </span>
                      <span className="font-bold">
                        {run.nodes_tested} / {run.total_gpus_tested}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-500">Next State: </span>
                      <span className="font-bold">{run.orchestration_next_state}</span>
                    </div>
                    <div>
                      <span className="text-slate-500">Watchdog (Agent 1): </span>
                      <span className="font-bold">{run.node_failure_agent_verdict}</span>
                    </div>
                    <div>
                      <span className="text-slate-500">Cooling (Agent 2): </span>
                      <span className="font-bold">{run.power_thermal_agent_verdict}</span>
                    </div>
                  </div>
                  {run.gate_failures.length > 0 && (
                    <div className="mt-2 rounded-lg bg-rose-50 p-2 text-[11px] font-semibold text-rose-800 dark:bg-rose-950/50 dark:text-rose-300">
                      Blocked by: {run.gate_failures.join(' • ')}
                    </div>
                  )}
                  <p className="mt-2 text-slate-700 dark:text-slate-300">
                    {run.narrative.what_happened}
                  </p>
                </div>

                {/* Quarantine / Hold Actions */}
                {qRecord && (
                  <div className="rounded-2xl border-2 border-rose-200 bg-rose-50/50 p-4 dark:border-rose-900 dark:bg-rose-950/20">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2 font-extrabold text-rose-900 dark:text-rose-200">
                          <Lock className="h-4 w-4" />
                          <span>
                            {qRecord.status} (Streak: {qRecord.failure_streak})
                          </span>
                        </div>
                        <p className="mt-1 text-[11px] text-slate-600 dark:text-slate-300">
                          {viewMode === 'simple' ? qRecord.plain_explanation : qRecord.reason}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          disabled={reviewingId === qRecord.node_id}
                          onClick={() => onAiReview(qRecord.node_id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-[11px] font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300"
                        >
                          <Sparkles className="h-3 w-3" />
                          {reviewingId === qRecord.node_id ? 'Checking...' : 'AI Check'}
                        </button>
                        {canRelease && (
                          <button
                            type="button"
                            disabled={releasingId === qRecord.node_id}
                            onClick={() => onRelease(qRecord.node_id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                          >
                            <Unlock className="h-3 w-3" />
                            {releasingId === qRecord.node_id ? 'Clearing...' : 'Clear Hold'}
                          </button>
                        )}
                      </div>
                    </div>

                    {aiReview && (
                      <div className="mt-3 rounded-xl border border-indigo-200 bg-white p-3 text-[11px] dark:border-indigo-900 dark:bg-slate-900">
                        <div className="mb-1 font-bold text-indigo-700 dark:text-indigo-300">
                          AI Pre-Release Verification ({aiReview.used_llm ? aiReview.model : 'Deterministic'})
                        </div>
                        <p className="mb-1.5 text-slate-700 dark:text-slate-300">{aiReview.summary}</p>
                        <ul className="list-disc space-y-0.5 pl-4 text-slate-600 dark:text-slate-300">
                          {aiReview.verification_checklist.map((item, idx) => (
                            <li key={idx}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}
              </>
            )
          )}
        </div>
      </div>
    </div>
  );
};
