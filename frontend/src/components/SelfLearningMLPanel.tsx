import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, RefreshCw, RotateCcw, ShieldCheck, Sparkles } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { MLSelfLearningStatus } from '../types/api';
import { apiFetch } from '../utils/apiClient';

export const SelfLearningMLPanel: React.FC = () => {
  const { user } = useAuth();
  const [status, setStatus] = useState<MLSelfLearningStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const canRetrain =
    user?.role === 'operator' || user?.role === 'admin' || user?.role === 'compute_sre';
  const canRollback = user?.role === 'operator' || user?.role === 'admin';

  const loadStatus = useCallback(async () => {
    try {
      const res = await apiFetch<MLSelfLearningStatus>('/api/ml/status');
      setStatus(res);
    } catch {
      // Ignore transient load error if backend needs restart
    }
  }, []);

  useEffect(() => {
    loadStatus();
  }, [loadStatus]);

  const handleRetrain = async () => {
    setBusy(true);
    setMsg(null);
    setError(null);
    try {
      const res = await apiFetch<{
        status: string;
        version_tag?: string;
        realtime_f1?: number;
        future_72h_roc_auc?: number;
      }>('/api/ml/retrain', { method: 'POST' });
      setMsg(
        res.status === 'PROMOTED'
          ? `Promoted ${res.version_tag} live! (Real-Time F1=${res.realtime_f1}, 72h AUC=${res.future_72h_roc_auc})`
          : `Retrain finished with status: ${res.status}`
      );
      await loadStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Retrain failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = async (versionTag: string) => {
    setBusy(true);
    setMsg(null);
    setError(null);
    try {
      await apiFetch(`/api/ml/rollback/${versionTag}`, { method: 'POST' });
      setMsg(`Rolled back live predictor to ${versionTag} cleanly.`);
      await loadStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Rollback failed.');
    } finally {
      setBusy(false);
    }
  };

  if (!status) {
    return null;
  }

  const pctToAuto = Math.min(
    100,
    Math.round((status.unconsumed_feedback_count / Math.max(1, status.retrain_threshold)) * 100)
  );

  return (
    <div className="card-surface space-y-5 p-5" data-testid="self-learning-ml-panel">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 rounded-full bg-indigo-100 px-2.5 py-0.5 text-[11px] font-bold text-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300">
            <Sparkles className="h-3 w-3" />
            <span>CLOSED-LOOP SELF-LEARNING MODEL • GOLDEN HOLDOUT GUARDED</span>
          </div>
          <h3 className="mt-1.5 text-base font-extrabold text-slate-900 dark:text-white">
            Agent 1 Adaptive LightGBM+XGBoost Feedback Pipeline
          </h3>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Automatically captures leak-free pre-fix telemetry when incidents resolve or transients clear, retrains
            with weighted replay every {status.retrain_threshold} verified outcomes, and validates against a frozen test window before hot-swapping.
          </p>
        </div>

        {canRetrain && (
          <button
            type="button"
            data-testid="ml-retrain-btn"
            disabled={busy}
            onClick={handleRetrain}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy ? 'animate-spin' : ''}`} />
            {busy ? 'Retraining Ensemble...' : 'Trigger Replay Retrain'}
          </button>
        )}
      </div>

      {msg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-bold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{msg}</span>
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-bold text-rose-700 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300">
          {error}
        </div>
      )}

      {/* Summary Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
          <div className="text-[11px] font-bold text-slate-500">Active Model Version</div>
          <div className="mt-1 flex items-center gap-1.5 text-xl font-black text-indigo-600 dark:text-indigo-400">
            <ShieldCheck className="h-4 w-4" />
            <span>{status.active_version}</span>
          </div>
        </div>
        <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
          <div className="text-[11px] font-bold text-slate-500">Replay Buffer Queue</div>
          <div className="mt-1 text-xl font-black">
            {status.unconsumed_feedback_count} / {status.retrain_threshold}
          </div>
          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
            <div
              className="h-full rounded-full bg-indigo-500 transition-all"
              style={{ width: `${pctToAuto}%` }}
            />
          </div>
        </div>
        <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
          <div className="text-[11px] font-bold text-slate-500">Verified Faults Learned</div>
          <div className="mt-1 text-xl font-black text-rose-600 dark:text-rose-400">
            {status.confirmed_fault_samples}
          </div>
        </div>
        <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
          <div className="text-[11px] font-bold text-slate-500">False-Positive Clears</div>
          <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
            {status.false_positive_samples}
          </div>
        </div>
      </div>

      {/* Model Version History */}
      <div className="grid gap-5 lg:grid-cols-12">
        <div className="overflow-x-auto lg:col-span-6">
          <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wider text-slate-500">
            Model Version Registry ({status.versions.length})
          </h4>
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-[10px] uppercase text-slate-500 dark:border-slate-800">
              <tr>
                <th className="py-1.5 pr-2">Ver</th>
                <th className="py-1.5 pr-2">RT F1 / AUC</th>
                <th className="py-1.5 pr-2">72h F1 / AUC</th>
                <th className="py-1.5 pr-2">Status</th>
                <th className="py-1.5">Rollback</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {status.versions.map((v) => (
                <tr key={v.id}>
                  <td className="py-2 pr-2 font-mono font-bold">
                    <div>{v.version_tag}</div>
                    <div className="text-[10px] font-normal text-slate-400">{v.feedback_rows_count} fb rows</div>
                  </td>
                  <td className="py-2 pr-2 font-mono">
                    {v.realtime_f1.toFixed(3)} / {v.realtime_roc_auc.toFixed(3)}
                  </td>
                  <td className="py-2 pr-2 font-mono">
                    {v.future_72h_f1.toFixed(3)} / {v.future_72h_roc_auc.toFixed(3)}
                  </td>
                  <td className="py-2 pr-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        v.is_active
                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                          : v.promotion_status === 'REJECTED_REGRESSION'
                          ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                          : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
                      }`}
                    >
                      {v.is_active ? 'LIVE CHAMPION' : v.promotion_status}
                    </span>
                  </td>
                  <td className="py-2">
                    {!v.is_active && v.promotion_status === 'ARCHIVED' && canRollback ? (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleRollback(v.version_tag)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[10px] font-bold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                      >
                        <RotateCcw className="h-3 w-3" />
                        Restore
                      </button>
                    ) : (
                      <span className="text-[10px] text-slate-400">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Recent Pre-Fix Labeled Feedback Samples */}
        <div className="overflow-x-auto lg:col-span-6">
          <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wider text-slate-500">
            Recent Pre-Fix Training Captures ({status.total_feedback_samples} total)
          </h4>
          <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
            {status.recent_feedback.slice(0, 12).map((f) => (
              <div
                key={f.feedback_id}
                className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 text-[11px] dark:border-slate-800"
              >
                <div>
                  <span className="font-mono font-bold">{f.node_id}</span>{' '}
                  <span className="text-slate-500">({f.gpu_model})</span>
                  <div className="text-[10px] text-slate-400">
                    {f.source_event_type} • XID {f.xid_error_code} • priors(fault={f.prior_verified_fault_fixes}, fp={f.prior_false_positive_clears})
                  </div>
                </div>
                <div className="text-right">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                      f.verified_y_realtime === 1 || f.verified_y_72h === 1
                        ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                        : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                    }`}
                  >
                    {f.operator_verdict}
                  </span>
                  <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                    {f.consumed_in_version ? `Trained: ${f.consumed_in_version}` : 'Queued for next train'}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
