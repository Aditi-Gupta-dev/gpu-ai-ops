import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Cpu,
  Loader2,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
  X,
  XCircle,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useLiveOps } from '../context/LiveOpsContext';
import { EntityLifecycleState, LifecycleStageType } from '../types/api';
import { apiFetch } from '../utils/apiClient';

interface IncidentStoryDrawerProps {
  open: boolean;
  entityId: string | null;
  initialStory?: EntityLifecycleState | null;
  onClose: () => void;
  onInspectRawTelemetry?: (entityId: string) => void;
  onLifecycleUpdated?: () => void;
}

const STAGE_ORDER: LifecycleStageType[] = [
  'ALERT_RAISED',
  'REMEDIATING',
  'BENCHMARK_TESTING',
  'RESOLVED',
];

export const IncidentStoryDrawer: React.FC<IncidentStoryDrawerProps> = ({
  open,
  entityId,
  initialStory,
  onClose,
  onInspectRawTelemetry,
  onLifecycleUpdated,
}) => {
  const { user } = useAuth();
  const { refreshOverview } = useLiveOps();
  const [story, setStory] = useState<EntityLifecycleState | null>(null);
  const [loading, setLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionNotes, setActionNotes] = useState('');
  const [feedbackBanner, setFeedbackBanner] = useState<string | null>(null);

  const canDecide =
    user?.role === 'operator' ||
    user?.role === 'admin' ||
    user?.role === 'compute_sre' ||
    user?.role === 'facilities_ops';

  const fetchStory = useCallback(async () => {
    if (!entityId) return;
    try {
      const data = await apiFetch<EntityLifecycleState>(`/api/lifecycle/${entityId}`);
      setStory(data);
    } catch {
      // No active lifecycle yet
    }
  }, [entityId]);

  useEffect(() => {
    if (!open || !entityId) return;
    setFeedbackBanner(null);
    if (initialStory && initialStory.entity_id === entityId) {
      setStory(initialStory);
      setLoading(false);
    } else {
      setLoading(true);
      fetchStory().finally(() => setLoading(false));
    }
  }, [open, entityId, initialStory, fetchStory]);

  // Smooth real-time polling while in non-terminal stage (ALERT_RAISED -> REMEDIATING -> BENCHMARK_TESTING)
  useEffect(() => {
    if (!open || !entityId || !story) return;
    const isTerminal =
      story.stage === 'RESOLVED' || story.stage === 'MANUAL_INTERVENTION_NEEDED';
    if (isTerminal) {
      onLifecycleUpdated?.();
      return;
    }

    const timer = window.setInterval(() => {
      fetchStory();
      refreshOverview().catch(() => {});
    }, 650);
    return () => window.clearInterval(timer);
  }, [open, entityId, story, fetchStory, refreshOverview, onLifecycleUpdated]);

  if (!open || !entityId) return null;

  const handleHumanDecision = async (
    action: 'APPROVE_RMA' | 'OVERRIDE_CLEAR' | 'ACKNOWLEDGE'
  ) => {
    if (!story) return;
    setActionBusy(action);
    setFeedbackBanner(null);
    try {
      const updated = await apiFetch<EntityLifecycleState>(
        `/api/lifecycle/${story.entity_id}/resolve-hitl`,
        {
          method: 'POST',
          body: JSON.stringify({
            action,
            notes: actionNotes || `${action} executed by ${user?.email}`,
          }),
        }
      );
      setStory(updated);
      setFeedbackBanner(
        action === 'OVERRIDE_CLEAR'
          ? `Override executed: ${updated.entity_id} lock cleared and restored to Emerald Green.`
          : action === 'APPROVE_RMA'
          ? `Physical RMA dispatched (${updated.escalation_ticket_id}); node safely drained & locked.`
          : `Escalation ${updated.escalation_ticket_id} acknowledged by ${user?.email}.`
      );
      await refreshOverview();
    } catch (err) {
      setFeedbackBanner(err instanceof Error ? err.message : 'Unable to execute decision.');
    } finally {
      setActionBusy(null);
    }
  };

  const isResolved = story?.stage === 'RESOLVED';
  const isManual = story?.stage === 'MANUAL_INTERVENTION_NEEDED';
  const stageIdx = story
    ? story.stage === 'MANUAL_INTERVENTION_NEEDED'
      ? 3
      : Math.max(0, STAGE_ORDER.indexOf(story.stage))
    : 0;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-xs"
      onClick={onClose}
      data-testid="incident-story-drawer"
    >
      <div
        className="flex h-full w-full max-w-2xl flex-col border-l border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Drawer Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <div>
            <div className="flex items-center gap-2">
              <Cpu className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
              <span className="text-lg font-black text-slate-900 dark:text-white">
                {entityId}
              </span>
              {story && (
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-extrabold ${
                    isResolved
                      ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                      : isManual
                      ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                      : 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                  }`}
                >
                  {story.lock_active ? (
                    <Lock className="h-3 w-3" />
                  ) : (
                    <CheckCircle2 className="h-3 w-3" />
                  )}
                  <span>{story.stage.replace(/_/g, ' ')}</span>
                </span>
              )}
            </div>
            {story && (
              <p className="mt-0.5 text-xs text-slate-500">
                Agent 4 Remediation &amp; Verification • {story.cluster_id} / {story.rack_id} • {story.gpu_model} ({story.active_gpu_count} GPUs) •{' '}
                {story.lifecycle_id}
              </p>
            )}
          </div>

          <div className="flex items-center gap-2">
            {onInspectRawTelemetry && (
              <button
                type="button"
                onClick={() => onInspectRawTelemetry(entityId)}
                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-[11px] font-bold text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                Raw Telemetry
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {loading && !story ? (
            <div className="flex h-48 items-center justify-center">
              <Loader2 className="h-7 w-7 animate-spin text-indigo-600" />
            </div>
          ) : !story ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500 dark:border-slate-800">
              No automated remediation &amp; benchmark run recorded yet for {entityId}. Run remediation from Agent 4 (Alert Triage Agent).
            </div>
          ) : (
            <>
              {/* Stepper Progress Header */}
              <div className="grid grid-cols-4 gap-2 text-[11px] font-bold">
                {[
                  { label: '1. Alert Triggered', active: stageIdx >= 0 },
                  { label: '2. Auto-Remediation', active: stageIdx >= 1 },
                  { label: '3. 4 Benchmarks', active: stageIdx >= 2 },
                  {
                    label: isManual ? '4. Escalated' : '4. Verdict',
                    active: stageIdx >= 3,
                  },
                ].map((s, idx) => (
                  <div
                    key={s.label}
                    className={`rounded-xl border px-2.5 py-2 text-center transition ${
                      idx === stageIdx && !isResolved && !isManual
                        ? 'border-amber-400 bg-amber-50 text-amber-900 dark:border-amber-600 dark:bg-amber-950/50 dark:text-amber-200'
                        : s.active
                        ? isManual && idx === 3
                          ? 'border-rose-400 bg-rose-50 text-rose-800 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-200'
                          : 'border-emerald-400 bg-emerald-50 text-emerald-800 dark:border-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-200'
                        : 'border-slate-200 bg-slate-50 text-slate-400 dark:border-slate-800 dark:bg-slate-800/40'
                    }`}
                  >
                    {s.label}
                  </div>
                ))}
              </div>

              {feedbackBanner && (
                <div className="flex items-center gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2.5 text-xs font-bold text-indigo-800 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-200">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  <span>{feedbackBanner}</span>
                </div>
              )}

              {/* Step 1: Alert Triggered */}
              <div className="relative rounded-2xl border border-rose-200 bg-rose-50/60 p-4 dark:border-rose-900/60 dark:bg-rose-950/20">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-rose-700 dark:text-rose-300">
                    <AlertTriangle className="h-4 w-4" />
                    <span>Step 1 — Alert Triggered &amp; Asset Cordoned</span>
                  </div>
                  <span className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2.5 py-0.5 text-[11px] font-black text-white">
                    <Cpu className="h-3 w-3" />
                    {story.active_gpu_count} GPUs • {story.gpu_hours_saved.toFixed(1)}h at risk
                  </span>
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2 rounded-xl bg-white/80 p-2.5 text-xs dark:bg-slate-900/70">
                  <div>
                    <span className="text-[10px] font-bold uppercase text-slate-400">Signal Breach</span>
                    <div className="font-mono font-bold text-rose-700 dark:text-rose-300">
                      {story.alert_type}
                    </div>
                  </div>
                  <div>
                    <span className="text-[10px] font-bold uppercase text-slate-400">
                      Measured vs Limit
                    </span>
                    <div className="font-mono font-semibold">
                      {story.alert_observed} <span className="text-slate-400">vs</span>{' '}
                      {story.alert_threshold}
                    </div>
                  </div>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                  {story.stage_narratives_json.ALERT_RAISED}
                </p>
              </div>

              {/* Step 2: Automated Action Taken */}
              <div
                className={`rounded-2xl border p-4 transition ${
                  stageIdx >= 1
                    ? 'border-amber-200 bg-amber-50/60 dark:border-amber-900/60 dark:bg-amber-950/20'
                    : 'border-slate-200 bg-slate-50/50 opacity-60 dark:border-slate-800 dark:bg-slate-900'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-amber-800 dark:text-amber-300">
                    {story.stage === 'REMEDIATING' ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Wrench className="h-4 w-4" />
                    )}
                    <span>Step 2 — Automated Recovery Executed</span>
                  </div>
                  {stageIdx >= 1 && (
                    <span className="rounded-full bg-amber-200 px-2 py-0.5 text-[10px] font-bold text-amber-900 dark:bg-amber-900 dark:text-amber-100">
                      {story.stage === 'REMEDIATING' ? 'EXECUTING...' : 'APPLIED'}
                    </span>
                  )}
                </div>
                <div className="mt-2 rounded-xl bg-white/80 p-2.5 font-mono text-[11px] text-slate-700 dark:bg-slate-900/70 dark:text-slate-200">
                  {story.remediation_action}
                </div>
                {stageIdx >= 1 && story.stage_narratives_json.REMEDIATING && (
                  <p className="mt-2 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                    {story.stage_narratives_json.REMEDIATING}
                  </p>
                )}
              </div>

              {/* Step 3: Rigorous Deterministic Benchmark Checklist */}
              <div
                className={`rounded-2xl border p-4 transition ${
                  stageIdx >= 2
                    ? 'border-indigo-200 bg-indigo-50/50 dark:border-indigo-900/60 dark:bg-indigo-950/20'
                    : 'border-slate-200 bg-slate-50/50 opacity-60 dark:border-slate-800 dark:bg-slate-900'
                }`}
              >
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-indigo-800 dark:text-indigo-300">
                    {story.stage === 'BENCHMARK_TESTING' ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <ShieldCheck className="h-4 w-4" />
                    )}
                    <span>
                      Step 3 — Production Verification Benchmarks ({story.benchmarks_passed_count}/
                      {story.benchmarks_total_count} Passed)
                    </span>
                  </div>
                </div>

                <div className="space-y-2">
                  {story.benchmark_results_json.map((bm) => (
                    <div
                      key={bm.test_id}
                      data-testid={`benchmark-row-${bm.test_id}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-xs dark:border-slate-800 dark:bg-slate-900"
                    >
                      <div className="max-w-sm">
                        <div className="font-bold text-slate-900 dark:text-white">
                          {bm.test_name}
                        </div>
                        <div className="mt-0.5 text-[11px] text-slate-500">
                          Target: <span className="font-mono font-semibold">{bm.target_benchmark}</span>
                        </div>
                        <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                          Measured: {bm.status === 'PENDING' ? 'Waiting...' : bm.measured_value}
                        </div>
                      </div>
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-black ${
                          bm.status === 'PASS'
                            ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                            : bm.status === 'FAIL'
                            ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                            : bm.status === 'RUNNING'
                            ? 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                            : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                        }`}
                      >
                        {bm.status === 'PASS' && <CheckCircle2 className="h-3.5 w-3.5" />}
                        {bm.status === 'FAIL' && <XCircle className="h-3.5 w-3.5" />}
                        {bm.status === 'RUNNING' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                        <span>{bm.status}</span>
                      </span>
                    </div>
                  ))}
                </div>

                {stageIdx >= 2 && story.stage_narratives_json.BENCHMARK_TESTING && (
                  <p className="mt-2.5 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                    {story.stage_narratives_json.BENCHMARK_TESTING}
                  </p>
                )}
              </div>

              {/* Step 4: Final Verdict Banner */}
              {(isResolved || isManual) && (
                <div
                  data-testid="lifecycle-verdict-banner"
                  className={`rounded-2xl border-2 p-4 ${
                    isResolved
                      ? 'border-emerald-400 bg-emerald-50 dark:border-emerald-700 dark:bg-emerald-950/40'
                      : 'border-rose-500 bg-rose-50 dark:border-rose-700 dark:bg-rose-950/40'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div
                      className={`flex items-center gap-2 text-sm font-black ${
                        isResolved
                          ? 'text-emerald-800 dark:text-emerald-300'
                          : 'text-rose-800 dark:text-rose-300'
                      }`}
                    >
                      {isResolved ? (
                        <CheckCircle2 className="h-5 w-5" />
                      ) : (
                        <ShieldAlert className="h-5 w-5" />
                      )}
                      <span>
                        {isResolved
                          ? 'All benchmarks passed — Node restored to production pool.'
                          : 'Manual Intervention Required — Escalated to Engineering'}
                      </span>
                    </div>
                    <span className="inline-flex items-center gap-1 rounded-full bg-white/80 px-2 py-0.5 text-[10px] font-bold text-slate-600 dark:bg-slate-900 dark:text-slate-300">
                      <Sparkles className="h-3 w-3 text-indigo-500" />
                      {story.used_llm ? `${story.provider}/${story.model}` : 'Deterministic Brief'}
                    </span>
                  </div>

                  {/* Plain-language LLM / Deterministic Outcome Brief */}
                  <div className="mt-3 rounded-xl bg-white/90 p-3 text-xs leading-relaxed text-slate-800 dark:bg-slate-900/80 dark:text-slate-200">
                    <div className="mb-1 flex items-center gap-1.5 text-[10px] font-extrabold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                      <Bot className="h-3.5 w-3.5" />
                      <span>Final Outcome Brief</span>
                    </div>
                    <p>{story.final_outcome_brief}</p>
                  </div>

                  {isResolved ? (
                    <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
                      <div className="rounded-xl bg-white/80 p-2.5 dark:bg-slate-900/70">
                        <span className="text-[10px] font-bold uppercase text-slate-500">
                          Active GPUs Restored
                        </span>
                        <div className="mt-0.5 text-lg font-black text-emerald-700 dark:text-emerald-300">
                          {story.active_gpu_count} GPUs ({story.gpu_model})
                        </div>
                      </div>
                      <div className="rounded-xl bg-white/80 p-2.5 dark:bg-slate-900/70">
                        <span className="text-[10px] font-bold uppercase text-slate-500">
                          Compute Goodput Saved
                        </span>
                        <div className="mt-0.5 text-lg font-black text-emerald-700 dark:text-emerald-300">
                          {story.gpu_hours_saved.toFixed(1)} GPU-hours
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="mt-3 space-y-3">
                      <div className="rounded-xl bg-white/80 p-2.5 text-xs dark:bg-slate-900/70">
                        <div className="font-bold text-rose-800 dark:text-rose-300">
                          Next Step ({story.escalation_ticket_id || 'Escalation Ticket'})
                        </div>
                        <div className="mt-0.5 text-slate-700 dark:text-slate-300">
                          {story.next_human_step}
                        </div>
                        {story.human_decision && (
                          <div className="mt-1 font-mono text-[11px] font-bold text-indigo-600 dark:text-indigo-400">
                            Recorded Human Action: {story.human_decision}
                          </div>
                        )}
                      </div>

                      {canDecide && (
                        <div className="space-y-2 rounded-xl border border-rose-200 bg-white/90 p-3 dark:border-rose-900 dark:bg-slate-900">
                          <input
                            value={actionNotes}
                            onChange={(e) => setActionNotes(e.target.value)}
                            placeholder="Optional engineer sign-off note (e.g. Dispatching field RMA)..."
                            className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                          />
                          <div className="flex flex-wrap gap-2">
                            <button
                              type="button"
                              data-testid="story-approve-rma-btn"
                              disabled={actionBusy !== null}
                              onClick={() => handleHumanDecision('APPROVE_RMA')}
                              className="inline-flex items-center gap-1 rounded-xl bg-rose-600 px-3 py-2 text-xs font-bold text-white hover:bg-rose-700 disabled:opacity-50"
                            >
                              <Wrench className="h-3.5 w-3.5" />
                              Approve RMA
                            </button>
                            <button
                              type="button"
                              data-testid="story-override-clear-btn"
                              disabled={actionBusy !== null}
                              onClick={() => handleHumanDecision('OVERRIDE_CLEAR')}
                              className="inline-flex items-center gap-1 rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              Override &amp; Clear
                            </button>
                            <button
                              type="button"
                              data-testid="story-acknowledge-btn"
                              disabled={actionBusy !== null}
                              onClick={() => handleHumanDecision('ACKNOWLEDGE')}
                              className="inline-flex items-center gap-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                            >
                              Acknowledge
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};
