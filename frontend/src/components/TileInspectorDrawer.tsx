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
import {
  Bot,
  CheckCircle2,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
  XCircle,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useLiveOps } from '../context/LiveOpsContext';
import {
  CoolingSynthesisResponse,
  HITLAction,
  HITLQueueOverview,
  IncidentBriefResponse,
  NodeDiagnosticResponse,
  NodeFailureScoreResult,
  PowerThermalEvaluationResult,
} from '../types/api';
import { apiFetch } from '../utils/apiClient';

interface TileInspectorDrawerProps {
  open: boolean;
  mode: 'node' | 'rack' | 'incident';
  entityId: string | null;
  incidentId?: string | null;
  onClose: () => void;
  onActionUpdated?: () => void;
}

export const TileInspectorDrawer: React.FC<TileInspectorDrawerProps> = ({
  open,
  mode,
  entityId,
  incidentId,
  onClose,
  onActionUpdated,
}) => {
  const { user } = useAuth();
  const { refreshOverview } = useLiveOps();

  const [loading, setLoading] = useState(false);
  const [nodeData, setNodeData] = useState<NodeFailureScoreResult | null>(null);
  const [rackData, setRackData] = useState<PowerThermalEvaluationResult | null>(null);
  const [history, setHistory] = useState<Record<string, unknown>[]>([]);
  const [nodeDiag, setNodeDiag] = useState<NodeDiagnosticResponse | null>(null);
  const [coolingSynth, setCoolingSynth] = useState<CoolingSynthesisResponse | null>(null);
  const [incBrief, setIncBrief] = useState<IncidentBriefResponse | null>(null);
  const [hitlActions, setHitlActions] = useState<HITLAction[]>([]);
  const [busyActionId, setBusyActionId] = useState<string | null>(null);
  const [actionBanner, setActionBanner] = useState<string | null>(null);

  const canOperate = user?.role === 'operator' || user?.role === 'admin';

  useEffect(() => {
    if (!open || !entityId) return;
    let active = true;
    setLoading(true);
    setActionBanner(null);
    setNodeData(null);
    setRackData(null);
    setHistory([]);
    setNodeDiag(null);
    setCoolingSynth(null);
    setIncBrief(null);
    setHitlActions([]);

    const load = async () => {
      try {
        const targetEntity = mode === 'incident' && incidentId ? incidentId : entityId;
        const hitlProm = apiFetch<HITLQueueOverview>(
          `/api/hitl/actions?entity_id=${encodeURIComponent(targetEntity)}&limit=10`
        );

        if (mode === 'node') {
          const [nfView, histRes, hitlRes, diagRes] = await Promise.all([
            apiFetch<{ nodes: NodeFailureScoreResult[] }>('/api/agents/node-failure'),
            apiFetch<{ points: Record<string, unknown>[] }>(
              `/api/agents/node-failure/history/${entityId}`
            ).catch(() => ({ points: [] })),
            hitlProm.catch(() => ({ actions: [] as HITLAction[] })),
            apiFetch<NodeDiagnosticResponse>(`/api/agents/node-failure/${entityId}/diagnose`, {
              method: 'POST',
            }).catch(() => null),
          ]);
          if (!active) return;
          setNodeData(nfView.nodes.find((n) => n.node_id === entityId) ?? null);
          setHistory(histRes.points);
          setHitlActions(hitlRes.actions);
          setNodeDiag(diagRes);
        } else if (mode === 'rack') {
          const [ptView, histRes, hitlRes, synthRes] = await Promise.all([
            apiFetch<{ evaluations: PowerThermalEvaluationResult[] }>('/api/agents/power-thermal'),
            apiFetch<{ points: Record<string, unknown>[] }>(
              `/api/agents/power-thermal/history/${entityId}`
            ).catch(() => ({ points: [] })),
            hitlProm.catch(() => ({ actions: [] as HITLAction[] })),
            apiFetch<CoolingSynthesisResponse>(`/api/agents/power-thermal/${entityId}/synthesize`, {
              method: 'POST',
            }).catch(() => null),
          ]);
          if (!active) return;
          setRackData(ptView.evaluations.find((r) => r.rack_id === entityId) ?? null);
          setHistory(histRes.points);
          setHitlActions(hitlRes.actions);
          setCoolingSynth(synthRes);
        } else if (mode === 'incident') {
          const histUrl = entityId.startsWith('rack-')
            ? `/api/agents/power-thermal/history/${entityId}`
            : `/api/agents/node-failure/history/${entityId}`;
          const [histRes, hitlRes, briefRes] = await Promise.all([
            apiFetch<{ points: Record<string, unknown>[] }>(histUrl).catch(() => ({ points: [] })),
            hitlProm.catch(() => ({ actions: [] as HITLAction[] })),
            incidentId
              ? apiFetch<IncidentBriefResponse>(`/api/alert-triage/incidents/${incidentId}/brief`, {
                  method: 'POST',
                }).catch(() => null)
              : Promise.resolve(null),
          ]);
          if (!active) return;
          setHistory(histRes.points);
          setHitlActions(hitlRes.actions);
          setIncBrief(briefRes);
        }
      } finally {
        if (active) setLoading(false);
      }
    };

    load();
    return () => {
      active = false;
    };
  }, [open, mode, entityId, incidentId]);

  if (!open || !entityId) return null;

  const handleDecision = async (action: HITLAction, decision: 'APPROVED' | 'REJECTED') => {
    setBusyActionId(action.action_id);
    setActionBanner(null);
    try {
      const updated = await apiFetch<HITLAction>(`/api/hitl/actions/${action.action_id}/decide`, {
        method: 'POST',
        body: JSON.stringify({
          decision,
          execute_immediately: decision === 'APPROVED',
          notes: `${decision} from Telemetry Inspector by ${user?.email}`,
        }),
      });
      setHitlActions((prev) =>
        prev.map((a) => (a.action_id === updated.action_id ? updated : a))
      );
      setActionBanner(
        decision === 'APPROVED'
          ? `Executed ${updated.action_type} (${updated.action_id}): ${updated.execution_result}`
          : `Rejected ${updated.action_type} (${updated.action_id}); lock cleared.`
      );
      await refreshOverview();
      onActionUpdated?.();
    } catch (err) {
      setActionBanner(err instanceof Error ? err.message : 'Failed to submit HITL decision.');
    } finally {
      setBusyActionId(null);
    }
  };

  const pendingActions = hitlActions.filter((a) => a.status === 'PENDING');
  const recentHandled = hitlActions.filter((a) => a.status !== 'PENDING').slice(0, 3);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-xs" onClick={onClose}>
      <div
        className="flex h-full w-full max-w-xl flex-col border-l border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Drawer Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <div>
            <div className="flex items-center gap-2">
              <span className="text-lg font-black text-slate-900 dark:text-white">
                {entityId}
              </span>
              {incidentId && (
                <span className="rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-bold text-rose-700 dark:bg-rose-950 dark:text-rose-300">
                  {incidentId}
                </span>
              )}
              {(nodeData?.hitl_lock_state && nodeData.hitl_lock_state !== 'NONE') ||
              (rackData?.hitl_lock_state && rackData.hitl_lock_state !== 'NONE') ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-slate-900 px-2 py-0.5 text-[11px] font-bold text-white">
                  <Lock className="h-3 w-3" />
                  {nodeData?.hitl_lock_state || rackData?.hitl_lock_state}
                </span>
              ) : null}
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {mode === 'node'
                ? 'Predictive Node Failure Inspector • Telemetry, Capacity & HITL Gate'
                : mode === 'rack'
                ? 'Cooling Optimization Inspector • Thermal Drift, Efficiency & HITL Gate'
                : 'Autonomous Incident Inspector • Blast Radius, Runbook & Failover Gate'}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close inspector drawer"
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Drawer Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-5 text-xs">
          {loading ? (
            <div className="flex h-48 items-center justify-center">
              <div className="h-7 w-7 animate-spin rounded-full border-4 border-indigo-600 border-t-transparent" />
            </div>
          ) : (
            <>
              {actionBanner && (
                <div className="flex items-center gap-2 rounded-xl border border-emerald-300 bg-emerald-50 p-3 font-bold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  <span>{actionBanner}</span>
                </div>
              )}

              {/* Compute Capacity & Risk Strip */}
              {mode === 'node' && nodeData && (
                <div className="grid grid-cols-3 gap-2.5">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">Risk Score</div>
                    <div className="mt-1 text-xl font-black text-rose-600 dark:text-rose-400">
                      {(nodeData.node_failure_risk_score ?? 0).toFixed(0)}/100
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">Active Job GPUs</div>
                    <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">
                      {nodeData.active_gpu_count ?? nodeData.node_gpu_count} GPUs
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">GPU-Hours at Risk</div>
                    <div className="mt-1 text-xl font-black text-indigo-600 dark:text-indigo-400">
                      {(nodeData.gpu_hours_at_risk ?? 0).toFixed(1)}h
                    </div>
                  </div>
                </div>
              )}

              {mode === 'node' && nodeData && (nodeData.goodput_at_risk_pct ?? 0) >= 8 && (
                <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-3 text-xs dark:border-indigo-900/60 dark:bg-indigo-950/30">
                  <div className="font-extrabold text-indigo-800 dark:text-indigo-300">
                    Checkpoint &amp; Goodput Advisor ({(nodeData.goodput_at_risk_pct ?? 0).toFixed(1)}% rollback drag)
                  </div>
                  <p className="mt-1 text-[11px] text-slate-700 dark:text-slate-300">
                    {nodeData.checkpoint_interval_min && nodeData.checkpoint_interval_min > 10
                      ? `Shortening checkpoint interval from ${nodeData.checkpoint_interval_min}m → 10m on ${nodeData.active_job_id || 'active run'} or running Agent 4 remediation/drain prevents wasted training steps.`
                      : `Trigger Agent 4 remediation or drain ${nodeData.node_id} to recover cluster goodput.`}
                  </p>
                </div>
              )}

              {mode === 'rack' && rackData && (
                <div className="grid grid-cols-3 gap-2.5">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">Throttling Risk</div>
                    <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">
                      {(rackData.throttling_risk_score ?? 0).toFixed(0)}/100
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">Goodput Preserved</div>
                    <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
                      {(rackData.goodput_preserved_pct ?? 0).toFixed(1)}%
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">Power Savings</div>
                    <div className="mt-1 text-lg font-black text-cyan-600 dark:text-cyan-400">
                      {(rackData.projected_power_savings_kw ?? 0).toFixed(1)} kW
                    </div>
                  </div>
                </div>
              )}

              {mode === 'incident' && incBrief && (
                <div className="grid grid-cols-3 gap-2.5">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">Blast Radius</div>
                    <div className="mt-1 text-sm font-black text-indigo-600 dark:text-indigo-400">
                      {incBrief.blast_radius_scope}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">GPU-Hours Saved</div>
                    <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
                      {incBrief.gpu_hours_saved.toFixed(1)}h
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                    <div className="text-[11px] text-slate-500">Verification Checks</div>
                    <div className="mt-1 text-xl font-black text-cyan-600 dark:text-cyan-400">
                      {incBrief.diagnostic_checks.length} Checks
                    </div>
                  </div>
                </div>
              )}

              {/* Direct HITL Approval Controls */}
              {pendingActions.length > 0 && (
                <div className="rounded-2xl border-2 border-amber-300 bg-amber-50/70 p-4 dark:border-amber-800 dark:bg-amber-950/30">
                  <div className="mb-2 flex items-center justify-between font-extrabold text-amber-900 dark:text-amber-200">
                    <span className="flex items-center gap-1.5">
                      <ShieldAlert className="h-4 w-4" />
                      HITL Approval Required ({pendingActions.length})
                    </span>
                    <span className="rounded bg-amber-200/80 px-2 py-0.5 text-[10px] text-amber-950">
                      PENDING
                    </span>
                  </div>
                  {pendingActions.map((act) => (
                    <div
                      key={act.action_id}
                      className="mt-2 rounded-xl border border-amber-200 bg-white p-3 dark:border-amber-900 dark:bg-slate-900"
                    >
                      <div className="flex items-center justify-between font-bold text-slate-900 dark:text-white">
                        <span>{act.action_type}</span>
                        <span className="text-emerald-600 dark:text-emerald-400">
                          Protects {act.gpu_hours_saved.toFixed(1)} GPU-hrs
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] text-slate-600 dark:text-slate-300">
                        {act.rationale_summary}
                      </p>
                      <div className="mt-3 flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          data-testid={`hitl-approve-${act.action_id}`}
                          disabled={!canOperate || busyActionId === act.action_id}
                          onClick={() => handleDecision(act, 'APPROVED')}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-emerald-700 disabled:opacity-50"
                        >
                          <ShieldCheck className="h-3.5 w-3.5" />
                          {busyActionId === act.action_id ? 'Executing...' : 'Approve & Execute'}
                        </button>
                        <button
                          type="button"
                          data-testid={`hitl-reject-${act.action_id}`}
                          disabled={!canOperate || busyActionId === act.action_id}
                          onClick={() => handleDecision(act, 'REJECTED')}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-bold text-rose-700 transition hover:bg-rose-100 disabled:opacity-50 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300"
                        >
                          <XCircle className="h-3.5 w-3.5" />
                          Reject
                        </button>
                        {!canOperate && (
                          <span className="text-[10px] text-slate-500">
                            Requires Operator or Admin role
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* LLM Diagnosis / Cooling Trade-off / 4-Part Incident Brief */}
              {nodeDiag && (
                <div className="rounded-2xl border border-indigo-200 bg-indigo-50/50 p-4 dark:border-indigo-900 dark:bg-indigo-950/30">
                  <div className="mb-2 flex items-center justify-between font-extrabold text-indigo-900 dark:text-indigo-200">
                    <span className="flex items-center gap-1.5">
                      <Bot className="h-4 w-4" />
                      AI Plain-Language Node Diagnosis
                    </span>
                    <span className="rounded bg-white px-2 py-0.5 text-[10px] font-bold text-indigo-700 dark:bg-slate-900 dark:text-indigo-300">
                      {nodeDiag.used_llm ? `LLM (${nodeDiag.model})` : 'Deterministic'}
                    </span>
                  </div>
                  <p className="font-semibold text-slate-800 dark:text-slate-100">
                    {nodeDiag.plain_diagnosis}
                  </p>
                  <p className="mt-2 text-slate-600 dark:text-slate-300">
                    <strong>If ignored:</strong> {nodeDiag.if_ignored_impact}
                  </p>
                  <p className="mt-2 rounded-lg bg-white/80 p-2 font-semibold text-indigo-800 dark:bg-slate-900/70 dark:text-indigo-300">
                    <strong>Recommended HITL Action:</strong> {nodeDiag.recommended_hitl_action}
                  </p>
                </div>
              )}

              {coolingSynth && (
                <div className="rounded-2xl border border-cyan-200 bg-cyan-50/50 p-4 dark:border-cyan-900 dark:bg-cyan-950/30">
                  <div className="mb-2 flex items-center justify-between font-extrabold text-cyan-900 dark:text-cyan-200">
                    <span className="flex items-center gap-1.5">
                      <Sparkles className="h-4 w-4" />
                      Cooling Trend & Trade-Off Synthesis
                    </span>
                    <span className="rounded bg-white px-2 py-0.5 text-[10px] font-bold text-cyan-700 dark:bg-slate-900 dark:text-cyan-300">
                      {coolingSynth.used_llm ? `LLM (${coolingSynth.model})` : 'Deterministic'}
                    </span>
                  </div>
                  <p className="font-semibold text-slate-800 dark:text-slate-100">
                    {coolingSynth.thermal_trend_summary}
                  </p>
                  <p className="mt-2 text-slate-600 dark:text-slate-300">
                    <strong>Trade-Off:</strong> {coolingSynth.operational_tradeoff}
                  </p>
                </div>
              )}

              {incBrief && (
                <div className="space-y-3 rounded-2xl border border-rose-200 bg-rose-50/40 p-4 dark:border-rose-900 dark:bg-rose-950/20">
                  <div className="flex items-center justify-between font-extrabold text-rose-900 dark:text-rose-200">
                    <span>Structured Incident Brief ({incBrief.incident_id})</span>
                    <span className="rounded bg-white px-2 py-0.5 text-[10px] font-bold text-rose-700 dark:bg-slate-900 dark:text-rose-300">
                      {incBrief.used_llm ? `LLM (${incBrief.model})` : 'Deterministic'}
                    </span>
                  </div>
                  <div>
                    <div className="text-[10px] font-bold uppercase text-slate-500">Root Cause Hypothesis</div>
                    <p className="mt-0.5 text-slate-800 dark:text-slate-100">{incBrief.root_cause_hypothesis}</p>
                  </div>
                  <div>
                    <div className="text-[10px] font-bold uppercase text-slate-500">Blast Radius</div>
                    <p className="mt-0.5 text-slate-800 dark:text-slate-100">{incBrief.blast_radius_summary}</p>
                  </div>
                  <div>
                    <div className="text-[10px] font-bold uppercase text-slate-500">Step-by-Step Remediation Runbook</div>
                    <ul className="mt-1 list-disc space-y-1 pl-4 text-slate-700 dark:text-slate-200">
                      {incBrief.remediation_runbook.map((step, i) => (
                        <li key={i}>{step}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <div className="text-[10px] font-bold uppercase text-slate-500">Executive Summary</div>
                    <p className="mt-0.5 font-semibold text-slate-800 dark:text-slate-100">
                      {incBrief.executive_summary}
                    </p>
                  </div>
                  <div>
                    <div className="mb-1 text-[10px] font-bold uppercase text-slate-500">
                      Automated Read-Only Diagnostic Checks
                    </div>
                    <div className="space-y-1">
                      {incBrief.diagnostic_checks.map((chk) => (
                        <div
                          key={chk.check_name}
                          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-900"
                        >
                          <div className="flex items-center justify-between font-bold">
                            <span>{chk.check_name}</span>
                            <span
                              className={
                                chk.status === 'FAIL'
                                  ? 'text-rose-600'
                                  : chk.status === 'WARN'
                                  ? 'text-amber-600'
                                  : 'text-emerald-600'
                              }
                            >
                              {chk.status}
                            </span>
                          </div>
                          <div className="text-[11px] text-slate-500">{chk.detail}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              {/* Telemetry History Chart */}
              {history.length > 0 && (
                <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                  <div className="mb-2 font-extrabold text-slate-900 dark:text-white">
                    Telemetry Trend History
                  </div>
                  <div className="h-44">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={history}>
                        <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                        <XAxis dataKey="timestamp_utc" hide />
                        <YAxis tick={{ fontSize: 10 }} />
                        <Tooltip />
                        {mode === 'rack' || entityId.startsWith('rack-') ? (
                          <Area
                            type="monotone"
                            dataKey="hbm_memory_temp_c"
                            name="HBM Temp °C"
                            stroke="#06b6d4"
                            fill="#06b6d4"
                            fillOpacity={0.2}
                          />
                        ) : (
                          <Area
                            type="monotone"
                            dataKey="hbm_remapped_rows"
                            name="HBM Remapped Rows"
                            stroke="#6366f1"
                            fill="#6366f1"
                            fillOpacity={0.2}
                          />
                        )}
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              )}

              {/* Recent HITL Audit History */}
              {recentHandled.length > 0 && (
                <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                  <div className="mb-2 font-bold text-slate-700 dark:text-slate-200">
                    Recent HITL Audit History
                  </div>
                  <div className="space-y-1.5">
                    {recentHandled.map((h) => (
                      <div
                        key={h.action_id}
                        className="rounded-lg bg-slate-50 p-2 text-[11px] dark:bg-slate-800/60"
                      >
                        <div className="flex justify-between font-bold">
                          <span>
                            {h.action_id} • {h.action_type}
                          </span>
                          <span>{h.status}</span>
                        </div>
                        <div className="text-slate-500">
                          {h.execution_result || h.decision_notes}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};
