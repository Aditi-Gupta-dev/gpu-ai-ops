import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  AlertOctagon,
  AlertTriangle,
  BookOpen,
  Bot,
  CheckCircle2,
  Cpu,
  GitMerge,
  History,
  Layers,
  Loader2,
  Play,
  ShieldAlert,
  Ticket,
  Users,
  Wrench,
} from 'lucide-react';
import { IncidentStoryDrawer } from '../components/IncidentStoryDrawer';
import { InfoTooltip } from '../components/InfoTooltip';
import { TelemetryHeatmap } from '../components/TelemetryHeatmap';
import { TileInspectorDrawer } from '../components/TileInspectorDrawer';
import { useAppSettings } from '../context/AppSettingsContext';
import { useAuth } from '../context/AuthContext';
import { useLiveOps } from '../context/LiveOpsContext';
import {
  AlertTriageOverview,
  EntityLifecycleState,
  IncidentDetailResponse,
  IncidentRecord,
  NormalizedAlert,
  RepairTicket,
  TriageAuditLogItem,
  TriageNodeTargetItem,
  TriageTopologyTargetsResponse,
} from '../types/api';
import { apiFetch } from '../utils/apiClient';
import { INCIDENT_HEATMAP_CATEGORIES, mapIncidentTileToItem } from '../utils/heatmapMappers';

const SEV_BADGE: Record<string, string> = {
  P1: 'bg-rose-100 text-rose-800 dark:bg-rose-950/70 dark:text-rose-300',
  P2: 'bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300',
  P3: 'bg-sky-100 text-sky-800 dark:bg-sky-950/70 dark:text-sky-300',
  P4: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
};

export const AlertTriagePage: React.FC = () => {
  const { viewMode } = useAppSettings();
  const { user } = useAuth();
  const { overview: liveOverview, lastUpdatedAt, refreshOverview } = useLiveOps();
  const [searchParams] = useSearchParams();

  const [overview, setOverview] = useState<AlertTriageOverview | null>(null);
  const [topologyTargets, setTopologyTargets] = useState<TriageTopologyTargetsResponse | null>(null);
  const [selectedClusterTarget, setSelectedClusterTarget] = useState<string>('');
  const [selectedNodeTarget, setSelectedNodeTarget] = useState<string>('');
  const [drillBusy, setDrillBusy] = useState<'auto_recovery' | 'persistent_fault' | 'incident' | null>(null);
  const [storyDrawer, setStoryDrawer] = useState<{
    open: boolean;
    entityId: string | null;
    initialStory?: EntityLifecycleState | null;
  }>({
    open: false,
    entityId: null,
    initialStory: null,
  });
  const [incidentGridScope, setIncidentGridScope] = useState<'rack' | 'node'>('rack');
  const [incidentCategory, setIncidentCategory] = useState<string>('severity');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerEntityId, setDrawerEntityId] = useState<string | null>(null);
  const [drawerIncidentId, setDrawerIncidentId] = useState<string | null>(null);
  const [filteredAlerts, setFilteredAlerts] = useState<NormalizedAlert[]>([]);
  const [metrics, setMetrics] = useState<{
    by_category: Record<string, number>;
    by_severity: Record<string, number>;
  } | null>(null);
  const [selectedIncidentId, setSelectedIncidentId] = useState<string>('');
  const [incidentDetail, setIncidentDetail] = useState<IncidentDetailResponse | null>(null);
  const [activeTab, setActiveTab] = useState<
    'incidents' | 'alerts' | 'tickets' | 'audit' | 'runbooks_owners'
  >('incidents');

  // RBAC Ticket Queue & Audit Log states
  const [ticketQueueFilter, setTicketQueueFilter] = useState<
    'ALL' | 'compute_sre' | 'facilities_ops' | 'AI_AUTO_RESOLVED' | 'admin'
  >('ALL');
  const [allTickets, setAllTickets] = useState<RepairTicket[]>([]);
  const [completingTicket, setCompletingTicket] = useState<RepairTicket | null>(null);
  const [completeActionNote, setCompleteActionNote] = useState(
    'Verified recovery metrics within nominal bounds and restored service.'
  );
  const [completeVerdict, setCompleteVerdict] = useState<
    'CONFIRMED_FAULT' | 'FALSE_POSITIVE_TRANSIENT' | 'BENIGN_REBOOT'
  >('CONFIRMED_FAULT');
  const [auditLogs, setAuditLogs] = useState<TriageAuditLogItem[]>([]);
  const [auditNodeFilter, setAuditNodeFilter] = useState('');
  const [auditModeFilter, setAuditModeFilter] = useState('');
  const [auditRefFilter, setAuditRefFilter] = useState('');

  // Filters
  const [clusterFilter, setClusterFilter] = useState('');
  const [rackFilter, setRackFilter] = useState('');
  const [nodeFilter, setNodeFilter] = useState('');
  const [gpuFilter, setGpuFilter] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [agentFilter, setAgentFilter] = useState('');
  const [startTimeFilter, setStartTimeFilter] = useState('');
  const [endTimeFilter, setEndTimeFilter] = useState('');

  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const canOperate =
    user?.role === 'operator' ||
    user?.role === 'admin' ||
    user?.role === 'compute_sre' ||
    user?.role === 'facilities_ops';

  const canActOnTicket = (t: RepairTicket): boolean => {
    if (!user) return false;
    if (user.role === 'admin' || user.role === 'operator') return true;
    if (user.role === 'compute_sre' || user.role === 'facilities_ops') {
      return (t.assigned_rbac_role ?? 'compute_sre') === user.role;
    }
    return false;
  };

  const inFlightRef = useRef(false);

  const loadAll = useCallback(async (force = false) => {
    if (inFlightRef.current && !force) return;
    inFlightRef.current = true;
    try {
      setLoadError(null);
      const [ov, topoImmediate] = await Promise.all([
        apiFetch<AlertTriageOverview>('/api/alert-triage/overview'),
        apiFetch<TriageTopologyTargetsResponse>('/api/alert-triage/topology-targets').catch(() => null),
      ]);
      setOverview(ov);
      if (ov.active_incidents.length > 0) {
        setSelectedIncidentId((prev) => prev ?? ov.active_incidents[0].incident_id);
      }
      if (topoImmediate) {
        setTopologyTargets(topoImmediate);
        const paramNode = searchParams.get('node');
        const paramCluster = searchParams.get('cluster');
        if (paramCluster) {
          setSelectedClusterTarget((prev) => prev || paramCluster);
        }
        if (paramNode) {
          setSelectedNodeTarget((prev) => prev || paramNode);
        } else if (paramCluster) {
          const clusterTopNode = topoImmediate.nodes.find((n) => n.cluster_id === paramCluster);
          if (clusterTopNode) setSelectedNodeTarget((prev) => prev || clusterTopNode.node_id);
        } else if (topoImmediate.nodes.length > 0) {
          setSelectedNodeTarget((prev) => prev || topoImmediate.nodes[0].node_id);
        }
      }

      const params = new URLSearchParams();
      params.set('limit', '80');
      if (clusterFilter) params.set('cluster_id', clusterFilter);
      if (rackFilter) params.set('rack_id', rackFilter);
      if (nodeFilter) params.set('node_id', nodeFilter);
      if (gpuFilter) params.set('gpu_id', gpuFilter);
      if (severityFilter) params.set('severity', severityFilter);
      if (agentFilter) params.set('source_agent', agentFilter);
      if (startTimeFilter) params.set('start_time', startTimeFilter);
      if (endTimeFilter) params.set('end_time', endTimeFilter);

      const tktParams = new URLSearchParams();
      tktParams.set('limit', '120');
      if (ticketQueueFilter === 'AI_AUTO_RESOLVED') {
        tktParams.set('resolution_mode', 'AI_AUTO_RESOLVED');
      } else if (ticketQueueFilter !== 'ALL') {
        tktParams.set('assigned_rbac_role', ticketQueueFilter);
      }

      const audParams = new URLSearchParams();
      audParams.set('limit', '150');
      if (auditNodeFilter.trim()) audParams.set('node_id', auditNodeFilter.trim());
      if (auditModeFilter) audParams.set('resolution_mode', auditModeFilter);
      if (auditRefFilter.trim()) {
        const val = auditRefFilter.trim();
        if (val.startsWith('INC-')) audParams.set('incident_id', val);
        else if (val.startsWith('TKT-')) audParams.set('ticket_id', val);
        else audParams.set('alert_id', val);
      }

      const [al, m, tkts, aud] = await Promise.all([
        apiFetch<NormalizedAlert[]>(`/api/alert-triage/alerts?${params.toString()}`),
        apiFetch<{ by_category: Record<string, number>; by_severity: Record<string, number> }>(
          '/api/alert-triage/metrics'
        ),
        apiFetch<RepairTicket[]>(`/api/alert-triage/tickets?${tktParams.toString()}`),
        apiFetch<{ triage_audit_logs?: TriageAuditLogItem[] }>(
          `/api/alert-triage/audit?${audParams.toString()}`
        ),
      ]);
      setFilteredAlerts(al);
      setMetrics(m);
      setAllTickets(tkts);
      setAuditLogs(aud.triage_audit_logs ?? []);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Unable to load Alert Triage API. Restart backend server if upgraded.');
    } finally {
      inFlightRef.current = false;
    }
  }, [
    clusterFilter,
    rackFilter,
    nodeFilter,
    gpuFilter,
    severityFilter,
    agentFilter,
    startTimeFilter,
    endTimeFilter,
    ticketQueueFilter,
    auditNodeFilter,
    auditModeFilter,
    auditRefFilter,
    searchParams,
  ]);

  useEffect(() => {
    loadAll();
  }, [loadAll, lastUpdatedAt]);

  useEffect(() => {
    if (!selectedIncidentId) return;
    apiFetch<IncidentDetailResponse>(`/api/alert-triage/incidents/${selectedIncidentId}`)
      .then(setIncidentDetail)
      .catch(() => {});
  }, [selectedIncidentId, lastUpdatedAt]);

  const handleAckTicket = async (ticket: RepairTicket) => {
    setBusyId(ticket.ticket_id);
    setActionMsg(null);
    setActionErr(null);
    try {
      await apiFetch(`/api/alert-triage/tickets/${ticket.ticket_id}/acknowledge`, {
        method: 'POST',
        body: JSON.stringify({ notes: `Acknowledged via Alert Triage UI by ${user?.email}` }),
      });
      setActionMsg(`Ticket ${ticket.ticket_id} acknowledged cleanly.`);
      await loadAll();
      if (selectedIncidentId) {
        const d = await apiFetch<IncidentDetailResponse>(`/api/alert-triage/incidents/${selectedIncidentId}`);
        setIncidentDetail(d);
      }
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : 'Unable to acknowledge ticket.');
    } finally {
      setBusyId(null);
    }
  };

  const handleEscalateTicket = async (ticket: RepairTicket) => {
    setBusyId(ticket.ticket_id);
    setActionMsg(null);
    setActionErr(null);
    try {
      await apiFetch(`/api/alert-triage/tickets/${ticket.ticket_id}/escalate`, {
        method: 'POST',
        body: JSON.stringify({
          reason: `Escalated by ${user?.email} (${user?.role}) for Cluster Command intervention.`,
          target_role: 'admin',
        }),
      });
      setActionMsg(`Ticket ${ticket.ticket_id} escalated to Admin Commander queue.`);
      await loadAll();
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : 'Unable to escalate ticket.');
    } finally {
      setBusyId(null);
    }
  };

  const handleCompleteTicket = async (ticket: RepairTicket) => {
    setBusyId(ticket.ticket_id);
    setActionMsg(null);
    setActionErr(null);
    try {
      await apiFetch(`/api/alert-triage/tickets/${ticket.ticket_id}/complete`, {
        method: 'POST',
        body: JSON.stringify({
          resolution_action: completeActionNote,
          operator_verdict: completeVerdict,
          notes: `Completed by ${user?.email} (${user?.role})`,
        }),
      });
      setCompletingTicket(null);
      setActionMsg(
        `Ticket ${ticket.ticket_id} completed (${completeVerdict}) — pre-fix telemetry sent to Agent 1 Self-Learning ML buffer.`
      );
      await loadAll();
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : 'Unable to complete ticket.');
    } finally {
      setBusyId(null);
    }
  };

  const handleResolveIncident = async (inc: IncidentRecord) => {
    setBusyId(inc.incident_id);
    setActionMsg(null);
    try {
      await apiFetch(`/api/alert-triage/incidents/${inc.incident_id}/resolve`, {
        method: 'POST',
        body: JSON.stringify({
          resolution_action: inc.resolution_action || 'Verified hardware recovery and cleared incident.',
          human_approved: true,
          notes: `Approved resolution by ${user?.email}`,
        }),
      });
      setActionMsg(`Incident ${inc.incident_id} resolved with explicit human sign-off.`);
      await loadAll();
      const d = await apiFetch<IncidentDetailResponse>(`/api/alert-triage/incidents/${inc.incident_id}`);
      setIncidentDetail(d);
    } finally {
      setBusyId(null);
    }
  };

  const filteredTargetNodes: TriageNodeTargetItem[] = useMemo(() => {
    const all = topologyTargets?.nodes ?? [];
    if (!selectedClusterTarget) return all;
    return all.filter((n) => n.cluster_id === selectedClusterTarget);
  }, [topologyTargets, selectedClusterTarget]);

  const activeNodeTargetObj = useMemo(
    () => filteredTargetNodes.find((n) => n.node_id === selectedNodeTarget) ?? filteredTargetNodes[0] ?? null,
    [filteredTargetNodes, selectedNodeTarget]
  );

  const handleTriggerNodeDrill = async (scenario: 'auto_recovery' | 'persistent_fault') => {
    const targetNode = activeNodeTargetObj;
    if (!targetNode) return;
    setDrillBusy(scenario);
    setActionMsg(null);
    setActionErr(null);
    try {
      const res = await apiFetch<EntityLifecycleState>('/api/alert-triage/simulate-node-event', {
        method: 'POST',
        body: JSON.stringify({
          cluster_id: targetNode.cluster_id,
          node_id: targetNode.node_id,
          scenario,
          step_delay_sec: 1.8,
        }),
      });
      // Open popup immediately so user sees live Step 1 -> 2 -> 3 -> 4 progress right away
      setStoryDrawer({ open: true, entityId: res.entity_id, initialStory: res });
      setActionMsg(
        `Agent 4 initiated ${scenario === 'auto_recovery' ? 'Auto-Recovery & 4-Benchmark Check' : 'Hardware Fault Isolation & RMA Gate'} on ${res.entity_id} (${res.cluster_id}).`
      );
      loadAll();
      refreshOverview().catch(() => {});
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : 'Unable to trigger Agent 4 remediation.');
    } finally {
      setDrillBusy(null);
    }
  };

  const handleRemediateIncident = async (inc: IncidentRecord) => {
    setDrillBusy('incident');
    setActionMsg(null);
    setActionErr(null);
    try {
      const res = await apiFetch<EntityLifecycleState>(
        `/api/alert-triage/incidents/${inc.incident_id}/remediate-verify`,
        {
          method: 'POST',
          body: JSON.stringify({ step_delay_sec: 1.8 }),
        }
      );
      setStoryDrawer({ open: true, entityId: res.entity_id, initialStory: res });
      setActionMsg(
        `Agent 4 launched automated recovery & 4-benchmark verification for ${inc.incident_id} (${res.entity_id}).`
      );
      loadAll();
      refreshOverview().catch(() => {});
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : 'Unable to run remediation verification.');
    } finally {
      setDrillBusy(null);
    }
  };

  const categoryChartData = useMemo(() => {
    if (!metrics) return [];
    return Object.entries(metrics.by_category)
      .map(([name, count]) => ({
        category: viewMode === 'simple' ? name.replace(/_/g, ' ') : name,
        count,
      }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 8);
  }, [metrics, viewMode]);

  if (!overview) {
    if (loadError) {
      return (
        <div className="card-surface p-6 text-sm">
          <div className="font-bold text-rose-600 dark:text-rose-400">Failed to load Alert Triage Agent</div>
          <p className="mt-1 text-slate-600 dark:text-slate-300">{loadError}</p>
          <button
            type="button"
            onClick={() => loadAll()}
            className="mt-3 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
          >
            Retry Connection
          </button>
        </div>
      );
    }
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-rose-600 border-t-transparent" />
      </div>
    );
  }

  const kpis = overview.kpis;
  const displayedIncidents = overview.active_incidents.filter((inc) => {
    if (clusterFilter && inc.cluster_id !== clusterFilter) return false;
    if (rackFilter && inc.rack_id !== rackFilter) return false;
    if (nodeFilter && !inc.node_id.includes(nodeFilter)) return false;
    if (severityFilter && inc.incident_severity !== severityFilter) return false;
    return true;
  });

  return (
    <div className="space-y-6">
      {/* Header & Business Pipeline Summary */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-2 rounded-full bg-rose-100 px-3 py-1 text-xs font-bold text-rose-800 dark:bg-rose-950/70 dark:text-rose-300">
            <AlertOctagon className="h-3.5 w-3.5" />
            <span>AGENT 4 OF 4 • TICK #{overview.tick_id} • {overview.sim_timestamp_utc}</span>
          </div>
          <h1 className="mt-2 text-2xl font-black text-slate-900 dark:text-white">
            Alert Triage Agent
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-600 dark:text-slate-300">
            {viewMode === 'simple'
              ? 'Watches every chip, cooling pipe, cable, and launch alarm — mutes duplicate noise, bundles linked problems into one clear incident, and hands a repair ticket to the right team.'
              : 'Autonomous normalization, 300s fingerprint deduplication (escalation-preserving), CDU/rack topology correlation, deterministic P1–P4 scoring, runbook matching & internal ITSM ticketing.'}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="font-bold text-slate-500">NOISE REDUCTION RATIO</div>
          <div className="mt-0.5 flex items-center gap-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
            <span>{kpis.noise_reduction_pct}%</span>
            <InfoTooltip metricKey="noise_reduction" align="right" />
          </div>
        </div>
      </div>

      {actionMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-bold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{actionMsg}</span>
        </div>
      )}

      {actionErr && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-bold text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{actionErr}</span>
        </div>
      )}

      {/* Closed-Loop AI Auto-Resolution & 2-Role RBAC Telemetry Strip */}
      <div className="card-surface p-4" data-testid="closed-loop-kpis">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
            <Bot className="h-4 w-4" />
            <span>Closed-Loop Automation &amp; 2-Role RBAC Strategy Routing</span>
          </div>
          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
            Signed-in RBAC: <span className="font-mono text-indigo-600 dark:text-indigo-400">{user?.role ?? 'guest'}</span>
          </span>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-xl bg-emerald-50/70 p-3 dark:bg-emerald-950/30">
            <div className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300">AI Auto-Resolved Tickets</div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="text-2xl font-black text-emerald-700 dark:text-emerald-300">
                {(kpis.ai_auto_resolved_tickets ?? 0).toLocaleString()}
              </span>
              <span className="text-xs font-bold text-emerald-600 dark:text-emerald-400">
                ({kpis.ai_auto_resolution_rate_pct ?? 0}% closed loop)
              </span>
            </div>
          </div>
          <div className="rounded-xl bg-cyan-50/70 p-3 dark:bg-cyan-950/30">
            <div className="text-[11px] font-bold text-cyan-800 dark:text-cyan-300">Compute &amp; Fabric SRE Open</div>
            <div className="mt-1 text-2xl font-black text-cyan-700 dark:text-cyan-300">
              {kpis.compute_sre_open_tickets ?? 0}
            </div>
            <div className="text-[10px] text-slate-500">GPU / NVLink / InfiniBand / Storage</div>
          </div>
          <div className="rounded-xl bg-amber-50/70 p-3 dark:bg-amber-950/30">
            <div className="text-[11px] font-bold text-amber-800 dark:text-amber-300">Cooling &amp; Facilities Ops Open</div>
            <div className="mt-1 text-2xl font-black text-amber-700 dark:text-amber-300">
              {kpis.facilities_ops_open_tickets ?? 0}
            </div>
            <div className="text-[10px] text-slate-500">CDU Thermal / DLC Flow / Power Cap</div>
          </div>
          <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
            <div className="text-[11px] font-bold text-slate-600 dark:text-slate-300">Manual RBAC Total Tickets</div>
            <div className="mt-1 text-2xl font-black">
              {(kpis.manual_rbac_tickets ?? 0).toLocaleString()}
            </div>
            <div className="text-[10px] text-slate-500">HITL-gated engineering actions</div>
          </div>
        </div>
        {kpis.auto_resolution_breakdown && Object.keys(kpis.auto_resolution_breakdown).length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="font-bold text-slate-500">AI Strategy Breakdown:</span>
            {Object.entries(kpis.auto_resolution_breakdown).map(([strat, cnt]) => (
              <span
                key={strat}
                className="rounded-lg border border-emerald-200 bg-white px-2 py-0.5 font-mono font-bold text-emerald-700 dark:border-emerald-900 dark:bg-slate-900 dark:text-emerald-300"
              >
                {strat}: {cnt}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Agent 4 Cluster / Node Remediation & 4-Benchmark Verification Runner */}
      {topologyTargets && (
        <div
          className="card-surface flex flex-wrap items-center justify-between gap-4 border border-indigo-200/80 bg-gradient-to-r from-indigo-50/70 via-white to-rose-50/40 p-4 dark:border-indigo-900/60 dark:from-indigo-950/30 dark:via-slate-900 dark:to-rose-950/20"
          data-testid="agent4-node-remediation-console"
        >
          <div>
            <div className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
              <Wrench className="h-4 w-4" />
              <span>Agent 4 • Cluster &amp; Node Remediation + 4-Benchmark Verification</span>
            </div>
            <p className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-300">
              Select any cluster and GPU node (nodes with live issues appear first) to run automated recovery or inject a fault through Agent 4&apos;s incident, ticket, and 4-benchmark verification pipeline.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Select Cluster"
              value={selectedClusterTarget}
              onChange={(e) => {
                const cls = e.target.value;
                setSelectedClusterTarget(cls);
                const firstMatch = (topologyTargets.nodes ?? []).find((n) => !cls || n.cluster_id === cls);
                if (firstMatch) setSelectedNodeTarget(firstMatch.node_id);
              }}
              className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-bold dark:border-slate-700 dark:bg-slate-900"
            >
              <option value="">All Clusters ({topologyTargets.clusters.length})</option>
              {topologyTargets.clusters.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>

            <select
              aria-label="Select Node"
              value={activeNodeTargetObj?.node_id ?? ''}
              onChange={(e) => setSelectedNodeTarget(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-bold dark:border-slate-700 dark:bg-slate-900"
            >
              {filteredTargetNodes.map((n) => (
                <option key={n.node_id} value={n.node_id}>
                  {n.node_id} ({n.cluster_id}/{n.rack_id} • {n.live_severity}
                  {n.open_incident_count > 0 ? ` • ${n.open_incident_count} open` : ''})
                </option>
              ))}
            </select>

            <button
              type="button"
              data-testid="triage-run-auto-recovery"
              disabled={!canOperate || !activeNodeTargetObj || drillBusy !== null}
              onClick={() => handleTriggerNodeDrill('auto_recovery')}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
            >
              {drillBusy === 'auto_recovery' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5" />
              )}
              <span>Run Auto-Recovery &amp; Verify</span>
            </button>

            <button
              type="button"
              data-testid="triage-run-hardware-fault"
              disabled={!canOperate || !activeNodeTargetObj || drillBusy !== null}
              onClick={() => handleTriggerNodeDrill('persistent_fault')}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-rose-700 disabled:opacity-50"
            >
              {drillBusy === 'persistent_fault' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <ShieldAlert className="h-3.5 w-3.5" />
              )}
              <span>Inject Hardware Fault (RMA Gate)</span>
            </button>

            {activeNodeTargetObj?.lifecycle_stage && (
              <button
                type="button"
                onClick={() =>
                  setStoryDrawer({
                    open: true,
                    entityId: activeNodeTargetObj.node_id,
                    initialStory: null,
                  })
                }
                className="inline-flex items-center gap-1 rounded-xl border border-indigo-300 bg-white px-3 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300"
              >
                <Play className="h-3 w-3" />
                <span>View Verification</span>
              </button>
            )}
          </div>
        </div>
      )}

      {/* Capacity & Containment Impact Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="card-surface p-3.5">
          <div className="flex items-center justify-between text-[11px] font-bold text-slate-500">
            <span>Active GPUs Impacted</span>
            <Cpu className="h-3.5 w-3.5 text-rose-500" />
          </div>
          <div className="mt-1 text-xl font-black text-rose-600 dark:text-rose-400">
            {overview.active_incidents
              .filter((i) => i.resolution_status === 'OPEN' || i.resolution_status === 'IN_PROGRESS')
              .reduce((acc, i) => acc + (i.affected_gpu_count || 0), 0)}{' '}
            GPUs
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Noise Reduction Ratio</div>
          <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">
            {kpis.noise_reduction_pct ?? 0}%
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">GPU-Hours Saved (MTTR Cut)</div>
          <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
            {(kpis.total_gpu_hours_saved ?? 0).toFixed(1)}h
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Pending HITL Failovers</div>
          <div className="mt-1 text-xl font-black text-indigo-600 dark:text-indigo-400">
            {kpis.pending_hitl_count ?? 0}
          </div>
        </div>
      </div>

      {/* Dedicated Autonomous Incident Blast-Radius Heatmap */}
      <TelemetryHeatmap
        title="Autonomous Incident Blast-Radius Heatmap"
        subtitle="Click any asset tile to inspect blast radius, 4-part Incident Brief, read-only diagnostic checks, and approve HITL failover/containment."
        variant={incidentGridScope === 'node' ? 'node' : 'rack'}
        items={(incidentGridScope === 'node'
          ? liveOverview?.incident_node_heatmap ?? []
          : liveOverview?.incident_heatmap ?? []
        ).map((t) => mapIncidentTileToItem(t, incidentCategory))}
        categories={INCIDENT_HEATMAP_CATEGORIES}
        activeCategory={incidentCategory}
        onCategoryChange={setIncidentCategory}
        selectedId={drawerEntityId}
        onSelectTile={(tile) => {
          const list =
            incidentGridScope === 'node'
              ? liveOverview?.incident_node_heatmap ?? []
              : liveOverview?.incident_heatmap ?? [];
          const match = list.find((x) => x.entity_id === tile.id);
          setDrawerEntityId(tile.id);
          setDrawerIncidentId(match?.incident_id ?? null);
          if (match?.incident_id) setSelectedIncidentId(match.incident_id);
          setDrawerOpen(true);
        }}
        headerRightSlot={
          <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-bold dark:border-slate-700 dark:bg-slate-800">
            <button
              type="button"
              onClick={() => setIncidentGridScope('rack')}
              className={`rounded-lg px-2.5 py-1 transition ${
                incidentGridScope === 'rack'
                  ? 'bg-white text-rose-600 shadow-sm dark:bg-slate-900 dark:text-rose-300'
                  : 'text-slate-600 dark:text-slate-300'
              }`}
            >
              25 Racks
            </button>
            <button
              type="button"
              onClick={() => setIncidentGridScope('node')}
              className={`rounded-lg px-2.5 py-1 transition ${
                incidentGridScope === 'node'
                  ? 'bg-white text-rose-600 shadow-sm dark:bg-slate-900 dark:text-rose-300'
                  : 'text-slate-600 dark:text-slate-300'
              }`}
            >
              50 Nodes
            </button>
          </div>
        }
      />

      {/* 8 Mandatory KPIs */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-8">
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Total Alerts</div>
          <div className="mt-1 text-xl font-black">{kpis.total_alerts.toLocaleString()}</div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Active Incidents</div>
          <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">{kpis.active_incidents}</div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">P1 Critical</div>
          <div className="mt-1 text-xl font-black text-rose-600 dark:text-rose-400">{kpis.critical_incidents}</div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Duplicates Muted</div>
          <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
            {kpis.duplicate_alerts_suppressed.toLocaleString()}
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Grouped Alerts</div>
          <div className="mt-1 text-xl font-black text-indigo-600 dark:text-indigo-400">
            {kpis.alerts_grouped_into_incidents.toLocaleString()}
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Unacknowledged</div>
          <div className="mt-1 text-xl font-black text-rose-600 dark:text-rose-400">
            {kpis.unacknowledged_incidents}
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="flex items-center text-[11px] font-bold text-slate-500">
            <span>MTTA</span>
            <InfoTooltip metricKey="mtta_mttr" />
          </div>
          <div className="mt-1 text-xl font-black">{kpis.mean_time_to_acknowledge_min}m</div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">MTTR</div>
          <div className="mt-1 text-xl font-black">{kpis.mean_time_to_resolve_min}m</div>
        </div>
      </div>

      {/* Filters Bar */}
      <div className="card-surface grid grid-cols-2 gap-2.5 p-3.5 sm:grid-cols-4 lg:grid-cols-8">
        <input
          value={clusterFilter}
          onChange={(e) => setClusterFilter(e.target.value)}
          placeholder="Cluster (cw-cls-01)"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <input
          value={rackFilter}
          onChange={(e) => setRackFilter(e.target.value)}
          placeholder="Rack (rack-01)"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <input
          value={nodeFilter}
          onChange={(e) => setNodeFilter(e.target.value)}
          placeholder="Node (cw-node-001)"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <input
          value={gpuFilter}
          onChange={(e) => setGpuFilter(e.target.value)}
          placeholder="GPU ID"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <select
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Severities</option>
          <option value="P1">P1 Critical</option>
          <option value="P2">P2 High</option>
          <option value="P3">P3 Medium</option>
          <option value="P4">P4 Low</option>
        </select>
        <select
          value={agentFilter}
          onChange={(e) => setAgentFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Source Agents</option>
          <option value="Agent 1">Agent 1 (Watchdog)</option>
          <option value="Agent 2">Agent 2 (Cooling & Power)</option>
          <option value="Agent 3">Agent 3 (Launchpad)</option>
          <option value="Agent 4">Agent 4 (Storage & Net)</option>
        </select>
        <input
          value={startTimeFilter}
          onChange={(e) => setStartTimeFilter(e.target.value)}
          placeholder="From YYYY-MM-DD"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <input
          value={endTimeFilter}
          onChange={(e) => setEndTimeFilter(e.target.value)}
          placeholder="To YYYY-MM-DD"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
      </div>

      {/* Correlated Incident Flow Visualizer + Noise Reduction Analytics */}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="card-surface p-5 lg:col-span-7">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-extrabold">
              <GitMerge className="h-4 w-4 text-rose-500" />
              {viewMode === 'simple'
                ? 'How Multiple Alerts Become One Clear Incident'
                : 'Alert Correlation Groups & Topology Merging'}
            </h2>
            <span className="text-xs font-semibold text-slate-500">
              {kpis.recurring_incidents} recurring faults tracked • {kpis.escalated_tickets} SLA escalations
            </span>
          </div>
          <div className="space-y-2.5 max-h-64 overflow-y-auto pr-1">
            {overview.correlations.slice(0, 8).map((cg) => (
              <button
                key={cg.correlation_group_id}
                type="button"
                onClick={() => {
                  setSelectedIncidentId(cg.incident_id);
                  setActiveTab('incidents');
                }}
                className="w-full rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-left transition hover:border-rose-400 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-mono font-bold text-indigo-600 dark:text-indigo-400">
                    {cg.correlation_group_id} → {cg.incident_id}
                  </span>
                  <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-bold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                    {cg.alert_count} raw alerts → 1 incident ({cg.suppressed_count} duplicates muted)
                  </span>
                </div>
                <div className="mt-1 text-xs text-slate-700 dark:text-slate-300">
                  {viewMode === 'simple'
                    ? `Grouped alarms around ${cg.rack_id} / ${cg.cdu_id}: ${cg.evidence_summary}`
                    : `Rule: ${cg.correlation_rule} | ${cg.cluster_id}/${cg.rack_id}/${cg.cdu_id} | ${cg.evidence_summary}`}
                </div>
              </button>
            ))}
          </div>
        </div>

        <div className="card-surface p-5 lg:col-span-5">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-extrabold">
            <Layers className="h-4 w-4 text-indigo-500" />
            {viewMode === 'simple' ? 'Top Root Causes Found' : 'Incident Volume by Root Cause Category'}
          </h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={categoryChartData} layout="vertical" margin={{ left: 10, right: 16 }}>
                <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                <XAxis type="number" tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="category" width={135} tick={{ fontSize: 10 }} />
                <Tooltip />
                <Bar dataKey="count" fill="#e11d48" radius={[0, 6, 6, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Workspace Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2 dark:border-slate-800">
        {[
          { id: 'incidents', label: 'Incident Board & Root Cause', icon: ShieldAlert },
          { id: 'alerts', label: 'Live Alert Stream', icon: AlertOctagon },
          { id: 'tickets', label: 'RBAC Ticket Queues & Actions', icon: Ticket },
          { id: 'audit', label: 'Audit Log & Node Timeline', icon: History },
          { id: 'runbooks_owners', label: 'Runbooks & Resource Owners', icon: BookOpen },
        ].map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setActiveTab(id as typeof activeTab)}
            className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-bold transition ${
              activeTab === id
                ? 'bg-rose-600 text-white shadow-sm'
                : 'bg-white text-slate-600 hover:bg-slate-100 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {/* Tab 1: Incident Management Board + Deep Dive */}
      {activeTab === 'incidents' && (
        <div className="grid gap-6 lg:grid-cols-12">
          <div className="card-surface p-5 lg:col-span-5">
            <h3 className="mb-3 text-sm font-extrabold">
              Incident Management Board ({displayedIncidents.length})
            </h3>
            <div className="space-y-2 max-h-[480px] overflow-y-auto pr-1">
              {displayedIncidents.map((inc) => (
                <button
                  key={inc.incident_id}
                  type="button"
                  onClick={() => setSelectedIncidentId(inc.incident_id)}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    selectedIncidentId === inc.incident_id
                      ? 'border-rose-500 bg-rose-50/70 dark:border-rose-600 dark:bg-rose-950/30'
                      : 'border-slate-200 hover:border-slate-300 dark:border-slate-800'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold">{inc.incident_id}</span>
                    <div className="flex items-center gap-1.5">
                      {inc.recurrence_flag && (
                        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                          RECURRING
                        </span>
                      )}
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${SEV_BADGE[inc.incident_severity]}`}>
                        {inc.incident_severity}
                      </span>
                    </div>
                  </div>
                  <div className="mt-1 text-xs font-semibold text-slate-800 dark:text-slate-200">
                    {inc.root_cause_category} • {inc.node_id} ({inc.rack_id})
                  </div>
                  <div className="mt-1 text-[11px] text-slate-500">
                    Status: {inc.resolution_status} • Team: {inc.assigned_team}
                  </div>
                </button>
              ))}
            </div>
          </div>

          <div className="card-surface p-5 lg:col-span-7">
            {incidentDetail ? (
              <div className="space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-base font-black">{incidentDetail.incident.incident_id}</span>
                      <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${SEV_BADGE[incidentDetail.incident.incident_severity]}`}>
                        {incidentDetail.incident.incident_severity}
                      </span>
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-bold dark:bg-slate-800">
                        {incidentDetail.incident.resolution_status}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-500">
                      {incidentDetail.incident.cluster_id} • {incidentDetail.incident.rack_id} • {incidentDetail.incident.node_id} • Detected {incidentDetail.incident.first_detected_at}
                    </p>
                  </div>
                  {canOperate && incidentDetail.incident.resolution_status !== 'RESOLVED' && incidentDetail.incident.resolution_status !== 'AUTO_RESOLVED' && (
                    <div className="flex flex-wrap items-center gap-2">
                      {incidentDetail.incident.node_id?.startsWith('cw-node-') && (
                        <button
                          type="button"
                          data-testid="remediate-verify-incident-btn"
                          disabled={drillBusy !== null}
                          onClick={() => handleRemediateIncident(incidentDetail.incident)}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                        >
                          {drillBusy === 'incident' ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Wrench className="h-3.5 w-3.5" />
                          )}
                          <span>Remediate &amp; Verify (4 Benchmarks)</span>
                        </button>
                      )}
                      <button
                        type="button"
                        data-testid="resolve-incident-btn"
                        disabled={busyId === incidentDetail.incident.incident_id}
                        onClick={() => handleResolveIncident(incidentDetail.incident)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Approve &amp; Resolve Incident
                      </button>
                    </div>
                  )}
                </div>

                <div className="rounded-xl border border-indigo-200 bg-indigo-50/60 p-3.5 text-xs dark:border-indigo-900 dark:bg-indigo-950/40">
                  <div className="font-bold text-indigo-800 dark:text-indigo-300">
                    {viewMode === 'simple' ? 'Plain-English Summary & What Agent 4 Did' : `Root Cause Analysis (${Math.round(incidentDetail.incident.confidence_score * 100)}% confidence)`}
                  </div>
                  <p className="mt-1 text-slate-800 dark:text-slate-200">
                    {viewMode === 'simple'
                      ? incidentDetail.incident.plain_explanation
                      : incidentDetail.incident.root_cause_description}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-3 text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                    <span>Affected GPUs: {incidentDetail.incident.affected_gpu_count}</span>
                    <span>Jobs Impacted: {incidentDetail.incident.affected_job_count} ({incidentDetail.incident.customer_impact})</span>
                    <span>Owner: {incidentDetail.incident.assigned_owner} ({incidentDetail.incident.assigned_team})</span>
                  </div>
                </div>

                {incidentDetail.runbook && (
                  <div className="rounded-xl border border-slate-200 p-3.5 text-xs dark:border-slate-800">
                    <div className="font-bold text-slate-800 dark:text-slate-200">
                      Matched Runbook: {incidentDetail.runbook.runbook_id} ({incidentDetail.runbook.requires_human_approval ? 'Human Approval Required' : 'Standard SOP'})
                    </div>
                    <p className="mt-1 text-slate-600 dark:text-slate-300">
                      <strong>Diagnostics:</strong> {incidentDetail.runbook.diagnostic_steps}
                    </p>
                    <p className="mt-1 text-emerald-700 dark:text-emerald-400">
                      <strong>Action:</strong> {incidentDetail.runbook.recommended_action}
                    </p>
                  </div>
                )}

                <div>
                  <h4 className="mb-2 text-xs font-extrabold uppercase tracking-wider text-slate-500">
                    Supporting Alerts ({incidentDetail.alerts.length})
                  </h4>
                  <div className="space-y-1.5 max-h-44 overflow-y-auto">
                    {incidentDetail.alerts.map((a) => (
                      <div
                        key={a.alert_id}
                        className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-xs dark:bg-slate-800/70"
                      >
                        <div>
                          <span className="font-mono font-bold">{a.alert_type}</span>{' '}
                          <span className="text-slate-500">• {a.gpu_id} ({a.source_agent})</span>
                          {viewMode === 'architect' && (
                            <div className="font-mono text-[10px] text-slate-400">
                              {a.event_id} • {a.metric_name}={a.observed_value} (thr {a.threshold_value})
                            </div>
                          )}
                        </div>
                        <span className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                          a.event_status === 'SUPPRESSED_DUPLICATE'
                            ? 'bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300'
                            : 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                        }`}>
                          {a.event_status}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="text-xs text-slate-500">Select an incident to inspect evidence and runbook guidance.</div>
            )}
          </div>
        </div>
      )}

      {/* Tab 2: Live Alert Stream */}
      {activeTab === 'alerts' && (
        <div className="card-surface overflow-x-auto p-5">
          <h3 className="mb-3 text-sm font-extrabold">Live Normalized Alert Stream ({filteredAlerts.length})</h3>
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500 dark:border-slate-800">
              <tr>
                <th className="py-2 pr-3">Timestamp</th>
                <th className="py-2 pr-3">Sev</th>
                <th className="py-2 pr-3">Location</th>
                <th className="py-2 pr-3">Source Agent</th>
                <th className="py-2 pr-3">Alert / Metric</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2">Incident</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {filteredAlerts.map((a) => (
                <tr key={a.alert_id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                  <td className="py-2 pr-3 font-mono text-[11px]">{a.timestamp}</td>
                  <td className="py-2 pr-3">
                    <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${SEV_BADGE[a.severity]}`}>
                      {a.severity}
                    </span>
                  </td>
                  <td className="py-2 pr-3 font-mono text-[11px]">
                    {a.cluster_id} / {a.rack_id} / {a.node_id}
                  </td>
                  <td className="py-2 pr-3">{a.source_agent}</td>
                  <td className="py-2 pr-3">
                    <div className="font-semibold">{a.alert_type}</div>
                    <div className="text-[11px] text-slate-500">
                      {viewMode === 'simple'
                        ? a.alert_message
                        : `${a.event_id} • ${a.metric_name}=${a.observed_value} vs ${a.threshold_value}`}
                    </div>
                  </td>
                  <td className="py-2 pr-3">
                    <span className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                      a.event_status === 'SUPPRESSED_DUPLICATE'
                        ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                        : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300'
                    }`}>
                      {a.event_status}
                    </span>
                  </td>
                  <td className="py-2 font-mono text-indigo-600 dark:text-indigo-400">
                    {a.incident_id || 'TRANSIENT'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Tab 3: Repair Tickets & 2-Role RBAC Queues */}
      {activeTab === 'tickets' && (
        <div className="card-surface space-y-4 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-extrabold">
                RBAC Repair Ticket Queues ({allTickets.length})
              </h3>
              <p className="text-[11px] text-slate-500">
                Tickets route by resolution strategy to <span className="font-mono font-bold">compute_sre</span> or{' '}
                <span className="font-mono font-bold">facilities_ops</span>, or resolve cleanly via{' '}
                <span className="font-mono font-bold">ai_autonomous</span>.
              </p>
            </div>
            <div className="flex flex-wrap gap-1.5 text-xs">
              {[
                { id: 'ALL', label: 'All Queues' },
                { id: 'compute_sre', label: 'Compute SRE RBAC' },
                { id: 'facilities_ops', label: 'Facilities Ops RBAC' },
                { id: 'AI_AUTO_RESOLVED', label: 'AI Auto-Resolved' },
                { id: 'admin', label: 'Escalated Commander' },
              ].map((q) => (
                <button
                  key={q.id}
                  type="button"
                  onClick={() => setTicketQueueFilter(q.id as typeof ticketQueueFilter)}
                  className={`rounded-lg px-2.5 py-1.5 text-[11px] font-bold transition ${
                    ticketQueueFilter === q.id
                      ? 'bg-indigo-600 text-white'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
                  }`}
                >
                  {q.label}
                </button>
              ))}
            </div>
          </div>

          {completingTicket && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-4 text-xs dark:border-indigo-900 dark:bg-indigo-950/40">
              <div className="mb-2 flex items-center justify-between font-extrabold">
                <span>
                  Complete Ticket {completingTicket.ticket_id} ({completingTicket.resolution_strategy})
                </span>
                <button
                  type="button"
                  onClick={() => setCompletingTicket(null)}
                  className="text-slate-500 hover:text-slate-700"
                >
                  Cancel
                </button>
              </div>
              <div className="grid gap-3 md:grid-cols-3">
                <input
                  value={completeActionNote}
                  onChange={(e) => setCompleteActionNote(e.target.value)}
                  placeholder="Describe verified fix applied..."
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs md:col-span-2 dark:border-slate-700 dark:bg-slate-900"
                />
                <select
                  value={completeVerdict}
                  onChange={(e) => setCompleteVerdict(e.target.value as typeof completeVerdict)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                >
                  <option value="CONFIRMED_FAULT">Verified Hardware/Thermal Fault (Train ML Positive)</option>
                  <option value="FALSE_POSITIVE_TRANSIENT">False Positive / Transient (Train ML Negative)</option>
                  <option value="BENIGN_REBOOT">Benign Scheduled Reboot (Train ML Negative)</option>
                </select>
              </div>
              <div className="mt-3 flex justify-end">
                <button
                  type="button"
                  data-testid="confirm-complete-ticket-btn"
                  disabled={busyId === completingTicket.ticket_id}
                  onClick={() => handleCompleteTicket(completingTicket)}
                  className="rounded-lg bg-emerald-600 px-3.5 py-1.5 font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  Mark Completed &amp; Feed Self-Learning ML
                </button>
              </div>
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500 dark:border-slate-800">
                <tr>
                  <th className="py-2 pr-3">Ticket / Incident</th>
                  <th className="py-2 pr-3">Sev</th>
                  <th className="py-2 pr-3">Summary &amp; Strategy</th>
                  <th className="py-2 pr-3">RBAC Role / Owner</th>
                  <th className="py-2 pr-3">Status &amp; SLA</th>
                  <th className="py-2">Actions (Ack / Escalate / Complete)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {allTickets.map((t) => {
                  const isClosed =
                    t.ticket_status === 'COMPLETED' ||
                    t.ticket_status === 'RESOLVED' ||
                    t.ticket_status === 'AUTO_RESOLVED';
                  const allowed = canOperate && canActOnTicket(t);
                  return (
                    <tr key={t.ticket_id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="py-2.5 pr-3 font-mono">
                        <div className="font-bold">{t.ticket_id}</div>
                        <div className="text-[11px] text-slate-500">{t.incident_id}</div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${SEV_BADGE[t.severity]}`}>
                          {t.severity}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3">
                        <div className="font-semibold">{t.title}</div>
                        <div className="mt-0.5 flex flex-wrap gap-1.5 text-[10px]">
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                            {t.resolution_strategy ?? 'GPU_DRAIN_RESET_OR_RMA'}
                          </span>
                          <span className="text-slate-500">{t.affected_resources}</span>
                        </div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`inline-block rounded-full px-2 py-0.5 font-mono text-[10px] font-bold ${
                            t.assigned_rbac_role === 'ai_autonomous'
                              ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                              : t.assigned_rbac_role === 'facilities_ops'
                              ? 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                              : t.assigned_rbac_role === 'admin'
                              ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                              : 'bg-cyan-100 text-cyan-800 dark:bg-cyan-950 dark:text-cyan-300'
                          }`}
                        >
                          {t.assigned_rbac_role ?? 'compute_sre'}
                        </span>
                        <div className="mt-0.5 text-[11px] text-slate-500">{t.assigned_owner}</div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <div className="font-bold">{t.ticket_status}</div>
                        {t.escalation_flag && (
                          <span className="inline-block rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-bold text-rose-800 dark:bg-rose-950 dark:text-rose-300">
                            ESCALATED {t.sla_breach_flag ? '• SLA BREACH' : ''}
                          </span>
                        )}
                        <div className="text-[10px] text-slate-400">
                          {t.completed_by ? `Done: ${t.completed_by}` : t.acknowledged_by ? `Ack: ${t.acknowledged_by}` : 'Unassigned'}
                        </div>
                      </td>
                      <td className="py-2.5">
                        {isClosed ? (
                          <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2 py-1 text-[11px] font-bold text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300">
                            <CheckCircle2 className="h-3 w-3" />
                            {t.ticket_status}
                          </span>
                        ) : allowed ? (
                          <div className="flex flex-wrap gap-1.5">
                            {t.ticket_status === 'OPEN' && (
                              <button
                                type="button"
                                data-testid={`ack-ticket-${t.ticket_id}`}
                                disabled={busyId === t.ticket_id}
                                onClick={() => handleAckTicket(t)}
                                className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                              >
                                <Wrench className="h-3 w-3" />
                                Acknowledge
                              </button>
                            )}
                            <button
                              type="button"
                              data-testid={`escalate-ticket-${t.ticket_id}`}
                              disabled={busyId === t.ticket_id}
                              onClick={() => handleEscalateTicket(t)}
                              className="inline-flex items-center gap-1 rounded-lg border border-rose-300 bg-rose-50 px-2 py-1 text-[11px] font-bold text-rose-700 hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
                            >
                              Escalate
                            </button>
                            <button
                              type="button"
                              data-testid={`complete-ticket-${t.ticket_id}`}
                              disabled={busyId === t.ticket_id}
                              onClick={() => setCompletingTicket(t)}
                              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-emerald-700"
                            >
                              Complete
                            </button>
                          </div>
                        ) : (
                          <span className="text-[11px] text-slate-400">
                            Queue locked to {t.assigned_rbac_role ?? 'compute_sre'}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 4: Unified Audit Log & Per-Node Failure / Triage Timeline */}
      {activeTab === 'audit' && (
        <div className="card-surface space-y-4 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="flex items-center gap-2 text-sm font-extrabold">
                <History className="h-4 w-4 text-indigo-500" />
                Immutable Closed-Loop Audit Log ({auditLogs.length} entries shown)
              </h3>
              <p className="text-[11px] text-slate-500">
                Tracks every GPU node, alert correlation, failure transition, AI autonomous verification, RBAC ticket action, and ML retraining promotion.
              </p>
            </div>
            <div className="flex flex-wrap gap-2 text-xs">
              <input
                value={auditNodeFilter}
                onChange={(e) => setAuditNodeFilter(e.target.value)}
                placeholder="Filter Node (cw-node-001)"
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
              />
              <input
                value={auditRefFilter}
                onChange={(e) => setAuditRefFilter(e.target.value)}
                placeholder="Alert / INC- / TKT- ID"
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
              />
              <select
                value={auditModeFilter}
                onChange={(e) => setAuditModeFilter(e.target.value)}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="">All Resolution Modes</option>
                <option value="AI_AUTO_RESOLVED">AI Auto-Resolved</option>
                <option value="MANUAL_RBAC">Manual RBAC</option>
              </select>
            </div>
          </div>

          <div className="max-h-[520px] overflow-x-auto overflow-y-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 border-b border-slate-200 bg-white text-[10px] uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-900">
                <tr>
                  <th className="py-2 pr-3">Timestamp</th>
                  <th className="py-2 pr-3">Event Type</th>
                  <th className="py-2 pr-3">Node / Alert / Ticket</th>
                  <th className="py-2 pr-3">Actor &amp; RBAC</th>
                  <th className="py-2 pr-3">Transition &amp; Strategy</th>
                  <th className="py-2">Audit Summary</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {auditLogs.map((a) => (
                  <tr key={a.audit_id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td className="py-2 pr-3 font-mono text-[11px]">{a.timestamp_utc}</td>
                    <td className="py-2 pr-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          a.resolution_mode === 'AI_AUTO_RESOLVED' || a.event_type.includes('AUTO')
                            ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                            : a.event_type.includes('ESCALAT') || a.event_type.includes('FAIL')
                            ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                            : 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300'
                        }`}
                      >
                        {a.event_type}
                      </span>
                    </td>
                    <td className="py-2 pr-3 font-mono text-[11px]">
                      <div className="font-bold">{a.node_id || a.rack_id || a.cluster_id || 'fleet'}</div>
                      <div className="text-[10px] text-slate-400">
                        {[a.alert_id, a.incident_id, a.ticket_id].filter(Boolean).join(' • ') || 'system'}
                      </div>
                    </td>
                    <td className="py-2 pr-3">
                      <div className="font-semibold">{a.actor_id}</div>
                      <div className="font-mono text-[10px] text-slate-400">
                        {a.assigned_rbac_role || a.actor_role}
                      </div>
                    </td>
                    <td className="py-2 pr-3 font-mono text-[10px]">
                      <div>
                        {a.previous_state || '—'} → {a.new_state}
                      </div>
                      {a.resolution_strategy && (
                        <div className="text-indigo-600 dark:text-indigo-400">{a.resolution_strategy}</div>
                      )}
                    </td>
                    <td className="py-2 text-[11px] text-slate-700 dark:text-slate-300">{a.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 4: Runbooks & Resource Ownership */}
      {activeTab === 'runbooks_owners' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="card-surface p-5">
            <h3 className="mb-3 flex items-center gap-2 text-sm font-extrabold">
              <BookOpen className="h-4 w-4 text-indigo-500" />
              Operational Runbook Library ({overview.runbooks.length})
            </h3>
            <div className="space-y-2 max-h-96 overflow-y-auto">
              {overview.runbooks.map((rb) => (
                <div key={rb.runbook_id} className="rounded-xl border border-slate-200 p-3 text-xs dark:border-slate-800">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-indigo-600 dark:text-indigo-400">
                      {rb.runbook_id} • {rb.alert_type}
                    </span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold dark:bg-slate-800">
                      {rb.severity} • {rb.requires_human_approval ? 'HITL Gate' : 'Standard'}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-600 dark:text-slate-300">{rb.recommended_action}</p>
                </div>
              ))}
            </div>
          </div>

          <div className="card-surface p-5">
            <h3 className="mb-3 flex items-center gap-2 text-sm font-extrabold">
              <Users className="h-4 w-4 text-emerald-500" />
              Resource Ownership & Escalation Roster ({overview.ownership.length})
            </h3>
            <div className="space-y-2 max-h-96 overflow-y-auto">
              {overview.ownership.map((ow) => (
                <div key={ow.owner_id} className="rounded-xl border border-slate-200 p-3 text-xs dark:border-slate-800">
                  <div className="flex items-center justify-between">
                    <span className="font-bold">{ow.team_name}</span>
                    <span className="font-mono text-[11px] text-slate-500">
                      {ow.cluster_id} / {ow.rack_id} / {ow.node_id}
                    </span>
                  </div>
                  <div className="mt-1 text-[11px] text-slate-600 dark:text-slate-300">
                    {ow.escalation_contact} • Shift: {ow.shift_information}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
      <TileInspectorDrawer
        open={drawerOpen}
        mode="incident"
        entityId={drawerEntityId}
        incidentId={drawerIncidentId}
        onClose={() => setDrawerOpen(false)}
        onActionUpdated={loadAll}
      />

      <IncidentStoryDrawer
        open={storyDrawer.open}
        entityId={storyDrawer.entityId}
        initialStory={storyDrawer.initialStory}
        onClose={() => {
          setStoryDrawer((prev) => ({ ...prev, open: false }));
          loadAll();
        }}
        onLifecycleUpdated={() => {
          loadAll();
        }}
        onInspectRawTelemetry={(eid) => {
          setStoryDrawer({ open: false, entityId: null, initialStory: null });
          setDrawerEntityId(eid);
          setDrawerIncidentId(null);
          setDrawerOpen(true);
        }}
      />
    </div>
  );
};
