import {
  IncidentHeatmapTile,
  NodeFailureScoreResult,
  NodeHeatmapTile,
  PowerThermalEvaluationResult,
  QuarantineRecord,
  RackHeatmapTile,
  TestOrchestrationResult,
} from '../types/api';
import { HeatmapTier, TelemetryTileItem } from '../components/TelemetryHeatmap';

export const LAUNCHPAD_HEATMAP_CATEGORIES = [
  { id: 'checks', label: 'Checks Passed (6-Step)' },
  { id: 'nccl', label: 'NCCL Speed %' },
  { id: 'fabric_sla', label: 'IB Fabric & SLA' },
];

export const NODE_HEATMAP_CATEGORIES = [
  { id: 'risk', label: 'Failure Risk %' },
  { id: 'ecc_xid', label: 'ECC / XID Error Rate' },
  { id: 'nvlink_fabric', label: 'NVLink / Fabric Health' },
];

export const COOLING_HEATMAP_CATEGORIES = [
  { id: 'temp', label: 'Temperature (°C)' },
  { id: 'throttling', label: 'Throttling Risk %' },
  { id: 'efficiency', label: 'Cooling Eff / Power (kW)' },
];

export const INCIDENT_HEATMAP_CATEGORIES = [
  { id: 'severity', label: 'Incident Severity' },
  { id: 'revenue', label: 'GPU-Hours Impact' },
  { id: 'containment', label: 'MTTR / Containment' },
];

function tierFromScore(score: number): { tier: HeatmapTier; hex: string } {
  if (score >= 75) return { tier: 'CRITICAL', hex: '#F9576E' };
  if (score >= 50) return { tier: 'HIGH_WARNING', hex: '#EC9208' };
  if (score >= 25) return { tier: 'WARNING', hex: '#F8C136' };
  return { tier: 'HEALTHY', hex: '#2EC48B' };
}

export function mapNodeScoreToTile(
  n: NodeFailureScoreResult,
  category: string
): TelemetryTileItem {
  const risk = n.node_failure_risk_score ?? Math.round(n.future_72h_fault_prob * 100);
  const eccRate = n.ecc_xid_error_rate ?? 0;
  const fabric = n.nvlink_fabric_health_pct ?? 100;
  const xid = Number(n.raw_telemetry.xid_error_code ?? 0);
  const hbm = Number(n.raw_telemetry.hbm_remapped_rows ?? 0);
  const pcie = Number(n.raw_telemetry.pcie_replay_per_min ?? 0);
  const ibRate = Number(n.raw_telemetry.ib_port_rate_gbps ?? 400);
  const lockState = n.hitl_lock_state ?? 'NONE';
  const isLocked = lockState !== 'NONE';

  let primaryMetric = `${Math.round(risk)}%`;
  let tier: HeatmapTier = (n.severity_tier as HeatmapTier) || tierFromScore(risk).tier;
  let tileHex = n.tile_hex || tierFromScore(risk).hex;

  if (category === 'ecc_xid') {
    primaryMetric = xid > 0 ? `Xid${xid}` : `${eccRate.toFixed(1)}`;
    const eccScore = xid > 0 && [48, 64, 74, 79, 95].includes(xid) ? 90 : eccRate * 12;
    const res = tierFromScore(lockState === 'CORDONED_DRAINED' ? 10 : eccScore);
    tier = res.tier;
    tileHex = res.hex;
  } else if (category === 'nvlink_fabric') {
    primaryMetric = `${Math.round(fabric)}%`;
    const fabScore = lockState === 'CORDONED_DRAINED' ? 10 : 100 - fabric;
    const res = tierFromScore(fabScore * 1.4);
    tier = res.tier;
    tileHex = res.hex;
  }

  return {
    id: n.node_id,
    shortId: n.node_id.replace('cw-node-', 'N'),
    primaryMetric,
    tier,
    tileHex,
    isLocked,
    lockLabel: isLocked ? lockState : undefined,
    activeGpus: n.active_gpu_count ?? (n.active_job_id === 'IDLE_NO_JOB' ? 0 : 8),
    revenueAtRiskUsd: n.estimated_revenue_at_risk_usd ?? 0,
    subtitle: `${n.gpu_model} • ${n.cluster_id}`,
    lifecycleStage: n.lifecycle_stage ?? null,
    lifecycleProgress: n.lifecycle_progress ?? null,
    lifecycleJustRestored: n.lifecycle_just_restored ?? false,
    tooltipLines: [
      { label: 'Failure Risk', value: `${Math.round(risk)}%` },
      { label: 'XID / HBM Rows', value: `${xid} / ${hbm}` },
      { label: 'PCIe / IB Rate', value: `${pcie.toFixed(1)}/m / ${ibRate}G` },
      { label: 'Fabric Health', value: `${fabric.toFixed(1)}%` },
    ],
  };
}

export function mapNodeHeatmapTile(
  n: NodeHeatmapTile,
  category: string
): TelemetryTileItem {
  const risk = n.node_failure_risk_score ?? Math.round(n.future_72h_prob * 100);
  const eccRate = n.ecc_xid_error_rate ?? 0;
  const fabric = n.nvlink_fabric_health_pct ?? 100;
  const xid = Number(n.xid_error_code ?? 0);
  const lockState = n.hitl_lock_state && n.hitl_lock_state !== 'NONE' ? n.hitl_lock_state : n.quarantine_status;
  const isLocked = lockState !== 'NONE' && lockState !== 'CLEARED';

  let primaryMetric = `${Math.round(risk)}%`;
  let tier: HeatmapTier = (n.severity_tier as HeatmapTier) || tierFromScore(risk).tier;
  let tileHex = n.tile_hex || tierFromScore(risk).hex;

  if (category === 'ecc_xid') {
    primaryMetric = xid > 0 ? `Xid${xid}` : `${eccRate.toFixed(1)}`;
    const eccScore = xid > 0 && [48, 64, 74, 79, 95].includes(xid) ? 90 : eccRate * 12;
    const res = tierFromScore(lockState === 'CORDONED_DRAINED' ? 10 : eccScore);
    tier = res.tier;
    tileHex = res.hex;
  } else if (category === 'nvlink_fabric') {
    primaryMetric = `${Math.round(fabric)}%`;
    const fabScore = lockState === 'CORDONED_DRAINED' ? 10 : 100 - fabric;
    const res = tierFromScore(fabScore * 1.4);
    tier = res.tier;
    tileHex = res.hex;
  }

  return {
    id: n.node_id,
    shortId: n.short_id || n.node_id.replace('cw-node-', 'N'),
    primaryMetric,
    tier,
    tileHex,
    isLocked,
    lockLabel: isLocked ? lockState : undefined,
    activeGpus: n.active_gpu_count ?? 0,
    revenueAtRiskUsd: n.estimated_revenue_at_risk_usd ?? 0,
    subtitle: `${n.gpu_model} • ${n.rack_id}`,
    lifecycleStage: n.lifecycle_stage ?? null,
    lifecycleProgress: n.lifecycle_progress ?? null,
    lifecycleJustRestored: n.lifecycle_just_restored ?? false,
    tooltipLines: [
      { label: 'Failure Risk', value: `${Math.round(risk)}%` },
      { label: 'XID / HBM Rows', value: `${xid} / ${n.hbm_remapped_rows ?? 0}` },
      { label: 'IB Link Rate', value: `${n.ib_port_rate_gbps ?? 400} Gbps` },
      { label: 'Fabric Health', value: `${fabric.toFixed(1)}%` },
    ],
  };
}

export function mapRackEvalToTile(
  r: PowerThermalEvaluationResult,
  category: string
): TelemetryTileItem {
  const peakTemp = Math.max(
    Number(r.raw_telemetry.gpu_core_temp_c ?? 0),
    Number(r.raw_telemetry.hbm_memory_temp_c ?? 0)
  );
  const effTemp =
    r.hitl_lock_state === 'COOLING_ADJUSTED' ? Math.max(56, peakTemp - 5) : peakTemp;
  const throttle = r.throttling_risk_score ?? 0;
  const eff = r.cooling_efficiency_pct ?? 95;
  const powerKw = Number(r.raw_telemetry.rack_power_draw_kw ?? 0);
  const capKw = Number(r.raw_telemetry.rack_power_cap_kw ?? 42);
  const lockState = r.hitl_lock_state ?? 'NONE';
  const isLocked = lockState !== 'NONE';

  let primaryMetric = `${effTemp.toFixed(0)}°C`;
  let secondaryLabel = `${r.facility_pue.toFixed(2)} PUE`;
  let tier: HeatmapTier = (r.severity_tier as HeatmapTier) || tierFromScore(throttle).tier;
  let tileHex = r.tile_hex || tierFromScore(throttle).hex;

  if (category === 'throttling') {
    primaryMetric = `${Math.round(throttle)}%`;
    secondaryLabel = r.is_sensor_fault ? 'Sensor Fault' : 'Throttle Risk';
  } else if (category === 'efficiency') {
    primaryMetric = `${powerKw.toFixed(0)}kW`;
    secondaryLabel = `${eff.toFixed(0)}% eff`;
    const pwrRatio = (powerKw / Math.max(1, capKw)) * 100;
    const res = tierFromScore(pwrRatio > 100 ? 85 : Math.max(0, 100 - eff) * 1.6);
    tier = res.tier;
    tileHex = res.hex;
  }

  return {
    id: r.rack_id,
    shortId: r.rack_id.replace('rack-', 'R'),
    primaryMetric,
    secondaryLabel,
    tier,
    tileHex,
    isLocked,
    lockLabel: isLocked ? lockState : undefined,
    activeGpus: r.active_gpu_count || r.rack_gpu_count || 8,
    revenueAtRiskUsd: r.estimated_revenue_protected_usd ?? 0,
    subtitle: `${r.cdu_id} • ${r.cooling_architecture}`,
    tooltipLines: [
      { label: 'Peak Temp', value: `${effTemp.toFixed(1)}°C` },
      { label: 'Throttling Risk', value: `${Math.round(throttle)}%` },
      { label: 'Power / Cap', value: `${powerKw.toFixed(1)} / ${capKw.toFixed(0)} kW` },
      { label: 'CDU Flow', value: `${Number(r.raw_telemetry.cdu_flow_rate_lpm ?? 0).toFixed(2)} L/m` },
    ],
  };
}

export function mapRackHeatmapTile(
  r: RackHeatmapTile,
  category: string
): TelemetryTileItem {
  const effTemp = r.peak_temp_c ?? Math.max(r.hbm_memory_temp_c, r.gpu_core_temp_c ?? 0);
  const throttle = r.throttling_risk_score ?? 0;
  const eff = r.cooling_efficiency_pct ?? 95;
  const powerKw = r.rack_power_draw_kw ?? 0;
  const lockState = r.hitl_lock_state ?? 'NONE';
  const isLocked = lockState !== 'NONE';

  let primaryMetric = `${effTemp.toFixed(0)}°C`;
  let secondaryLabel = `${(r.facility_pue ?? 1.15).toFixed(2)} PUE`;
  let tier: HeatmapTier = (r.severity_tier as HeatmapTier) || tierFromScore(throttle).tier;
  let tileHex = r.tile_hex || tierFromScore(throttle).hex;

  if (category === 'throttling') {
    primaryMetric = `${Math.round(throttle)}%`;
    secondaryLabel = r.is_sensor_fault ? 'Sensor Fault' : 'Throttle Risk';
  } else if (category === 'efficiency') {
    primaryMetric = `${powerKw.toFixed(0)}kW`;
    secondaryLabel = `${eff.toFixed(0)}% eff`;
    const pwrRatio = (powerKw / Math.max(1, r.rack_power_cap_kw || 42)) * 100;
    const res = tierFromScore(pwrRatio > 100 ? 85 : Math.max(0, 100 - eff) * 1.6);
    tier = res.tier;
    tileHex = res.hex;
  }

  return {
    id: r.rack_id,
    shortId: r.short_id || r.rack_id.replace('rack-', 'R'),
    primaryMetric,
    secondaryLabel,
    tier,
    tileHex,
    isLocked,
    lockLabel: isLocked ? lockState : undefined,
    activeGpus: r.active_gpu_count ?? 8,
    revenueAtRiskUsd: r.estimated_revenue_protected_usd ?? 0,
    subtitle: `${r.cdu_id} • ${r.cooling_architecture}`,
    tooltipLines: [
      { label: 'Peak Temp', value: `${effTemp.toFixed(1)}°C` },
      { label: 'Throttling Risk', value: `${Math.round(throttle)}%` },
      { label: 'Power / Cap', value: `${powerKw.toFixed(1)} / ${r.rack_power_cap_kw.toFixed(0)} kW` },
      { label: 'CDU Flow', value: `${(r.cdu_flow_rate_lpm ?? 0).toFixed(2)} L/m` },
    ],
  };
}

export function mapIncidentTileToItem(
  t: IncidentHeatmapTile,
  category: string
): TelemetryTileItem {
  const lockState = t.hitl_lock_state || 'NONE';
  const isLocked = lockState !== 'NONE';

  let primaryMetric: string = t.incident_severity;
  let secondaryLabel: string | undefined =
    t.blast_radius_scope !== 'NONE' ? t.blast_radius_scope : 'NOMINAL';
  let tier: HeatmapTier = t.severity_tier;
  let tileHex = t.tile_hex;

  if (category === 'revenue') {
    primaryMetric = `${t.gpu_hours_saved.toFixed(0)}h`;
    secondaryLabel = `${t.active_gpu_count} GPUs`;
    const revScore =
      t.containment_status === 'CONTAINED'
        ? 10
        : t.gpu_hours_saved >= 40
        ? 85
        : t.gpu_hours_saved >= 15
        ? 60
        : t.gpu_hours_saved > 0
        ? 35
        : 10;
    const res = tierFromScore(revScore);
    tier = res.tier;
    tileHex = res.hex;
  } else if (category === 'containment') {
    primaryMetric =
      t.containment_status === 'NOMINAL'
        ? 'OK'
        : t.containment_status === 'CONTAINED'
        ? 'CONTAINED'
        : `${t.mttr_minutes}m`;
    secondaryLabel = t.containment_status;
  }

  return {
    id: t.entity_id,
    shortId: t.short_id,
    primaryMetric,
    secondaryLabel,
    tier,
    tileHex,
    isLocked,
    lockLabel: isLocked ? lockState : undefined,
    activeGpus: t.active_gpu_count,
    revenueAtRiskUsd: t.estimated_revenue_at_risk_usd,
    subtitle: `${t.cluster_id} • ${t.blast_radius_scope}`,
    tooltipLines: [
      { label: 'Incident', value: t.incident_id || 'None' },
      { label: 'Severity / Scope', value: `${t.incident_severity} / ${t.blast_radius_scope}` },
      { label: 'GPU-Hours Saved', value: `${t.gpu_hours_saved.toFixed(1)}h` },
      { label: 'Containment', value: t.containment_status },
    ],
  };
}

export function mapLaunchpadRunToTile(
  run: TestOrchestrationResult,
  triageByNode: Record<string, QuarantineRecord>,
  category: string
): TelemetryTileItem {
  const passedStages = run.stages.filter(
    (s) => s.status === 'PASSED' || s.status === 'RETRIED_PASSED'
  ).length;
  const totalStages = Math.max(1, run.stages.length);
  const q = triageByNode[run.node_id];
  const isLocked = Boolean(
    q ? q.status === 'QUARANTINED' || q.status === 'CLUSTER_HELD' : run.quarantined_persisted || run.cluster_held
  );
  const lockLabel = q?.status || (run.quarantined_persisted ? 'QUARANTINED' : run.cluster_held ? 'CLUSTER_HELD' : undefined);

  let primaryMetric = `${passedStages}/${totalStages}`;
  let tier: HeatmapTier = 'HEALTHY';
  let tileHex = '#2EC48B';

  if (category === 'nccl') {
    primaryMetric = `${run.nccl_efficiency_pct.toFixed(0)}%`;
    const ncclScore =
      run.nccl_efficiency_pct >= 92
        ? 10
        : run.nccl_efficiency_pct >= 88
        ? 35
        : run.nccl_efficiency_pct >= 80
        ? 65
        : 90;
    const res = tierFromScore(ncclScore);
    tier = res.tier;
    tileHex = res.hex;
  } else if (category === 'fabric_sla') {
    primaryMetric = `${run.ib_fabric_healthy_pct.toFixed(0)}%`;
    const fabScore =
      run.ib_fabric_healthy_pct >= 100 && run.sla_status === 'ON_TRACK'
        ? 10
        : run.ib_fabric_healthy_pct >= 100
        ? 35
        : 85;
    const res = tierFromScore(fabScore);
    tier = res.tier;
    tileHex = res.hex;
  } else {
    if (passedStages === totalStages && run.predicted_cluster_verdict === 'PASS') {
      tier = 'HEALTHY';
      tileHex = '#2EC48B';
    } else if (passedStages >= totalStages - 1) {
      tier = 'WARNING';
      tileHex = '#F8C136';
    } else if (passedStages >= totalStages - 2) {
      tier = 'HIGH_WARNING';
      tileHex = '#EC9208';
    } else {
      tier = 'CRITICAL';
      tileHex = '#F9576E';
    }
  }

  return {
    id: run.node_id,
    shortId: run.node_id.replace('cw-node-', 'N'),
    primaryMetric,
    tier,
    tileHex,
    isLocked,
    lockLabel,
    activeGpus: run.total_gpus_tested,
    revenueAtRiskUsd: 0,
    subtitle: `${run.cluster_id} • ${run.gpu_model}`,
    tooltipLines: [
      { label: 'Run / Verdict', value: `${run.run_id} (${run.predicted_cluster_verdict})` },
      { label: 'Checks Passed', value: `${passedStages} / ${totalStages}` },
      { label: 'NCCL / IB', value: `${run.nccl_efficiency_pct.toFixed(1)}% / ${run.ib_fabric_healthy_pct.toFixed(1)}%` },
      { label: 'SLA Status', value: `${run.sla_status} (${run.elapsed_bringup_hours}h)` },
    ],
  };
}

export function mapLaunchpadClusterToTile(
  clusterId: string,
  runs: TestOrchestrationResult[],
  triageByNode: Record<string, QuarantineRecord>,
  category: string
): TelemetryTileItem {
  const totalRuns = Math.max(1, runs.length);
  const passedRuns = runs.filter((r) => r.predicted_cluster_verdict === 'PASS').length;
  const totalChecks = runs.reduce((acc, r) => acc + r.stages.length, 0) || 6;
  const passedChecks = runs.reduce(
    (acc, r) =>
      acc +
      r.stages.filter((s) => s.status === 'PASSED' || s.status === 'RETRIED_PASSED').length,
    0
  );
  const avgNccl = runs.reduce((acc, r) => acc + r.nccl_efficiency_pct, 0) / totalRuns;
  const avgIb = runs.reduce((acc, r) => acc + r.ib_fabric_healthy_pct, 0) / totalRuns;
  const totalGpus = runs.reduce((acc, r) => acc + r.total_gpus_tested, 0);
  const lockedCount = runs.filter((r) => {
    const q = triageByNode[r.node_id];
    return q ? q.status === 'QUARANTINED' || q.status === 'CLUSTER_HELD' : r.quarantined_persisted || r.cluster_held;
  }).length;
  const slaBreaches = runs.filter((r) => r.sla_status === 'BREACHED').length;

  let primaryMetric = `${passedChecks}/${totalChecks} checks`;
  let secondaryLabel = `${passedRuns}/${runs.length} ready`;
  let tier: HeatmapTier = 'HEALTHY';
  let tileHex = '#2EC48B';

  if (category === 'nccl') {
    primaryMetric = `${avgNccl.toFixed(1)}%`;
    secondaryLabel = `Target ≥92%`;
    const score = avgNccl >= 92 ? 10 : avgNccl >= 88 ? 35 : avgNccl >= 80 ? 65 : 90;
    const res = tierFromScore(score);
    tier = res.tier;
    tileHex = res.hex;
  } else if (category === 'fabric_sla') {
    primaryMetric = `${avgIb.toFixed(1)}% IB`;
    secondaryLabel = slaBreaches > 0 ? `${slaBreaches} SLA breach` : 'SLA on track';
    const score = avgIb >= 100 && slaBreaches === 0 ? 10 : avgIb >= 98 ? 40 : 85;
    const res = tierFromScore(score);
    tier = res.tier;
    tileHex = res.hex;
  } else {
    const pct = (passedChecks / totalChecks) * 100;
    if (passedRuns === runs.length && pct === 100) {
      tier = 'HEALTHY';
      tileHex = '#2EC48B';
    } else if (pct >= 80) {
      tier = 'WARNING';
      tileHex = '#F8C136';
    } else if (pct >= 65) {
      tier = 'HIGH_WARNING';
      tileHex = '#EC9208';
    } else {
      tier = 'CRITICAL';
      tileHex = '#F9576E';
    }
  }

  return {
    id: clusterId,
    shortId: clusterId.replace('cw-cls-', 'CLS-'),
    primaryMetric,
    secondaryLabel,
    tier,
    tileHex,
    isLocked: lockedCount > 0,
    lockLabel: lockedCount > 0 ? `${lockedCount} node(s) quarantined/held` : undefined,
    activeGpus: totalGpus,
    revenueAtRiskUsd: 0,
    subtitle: `${runs.length} nodes • ${runs[0]?.gpu_model ?? ''}`,
    tooltipLines: [
      { label: 'Checks Passed', value: `${passedChecks} / ${totalChecks}` },
      { label: 'Nodes Ready', value: `${passedRuns} / ${runs.length}` },
      { label: 'Avg NCCL / IB', value: `${avgNccl.toFixed(1)}% / ${avgIb.toFixed(1)}%` },
      { label: 'Locked Nodes', value: `${lockedCount}` },
    ],
  };
}
