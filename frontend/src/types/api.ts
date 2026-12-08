export type RoleType =
  | 'viewer'
  | 'operator'
  | 'compute_sre'
  | 'facilities_ops'
  | 'admin'
  | 'finance';
export type ViewMode = 'simple' | 'architect';
export type SeverityType = 'OK' | 'WARNING' | 'CRITICAL' | 'SENSOR_FAULT';

export interface UserProfile {
  id: number;
  email: string;
  full_name: string;
  role: RoleType;
  is_active: boolean;
  created_at: string;
}

export interface AuthTokensResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in_seconds: number;
  user: UserProfile;
}

export interface PlainEnglishNarrative {
  plain_title: string;
  what_happened: string;
  everyday_analogy: string;
  why_it_matters: string;
  what_agent_did_automatically: string;
  verdict: 'HEALTHY' | 'WATCH' | 'ACTION_TAKEN' | 'CRITICAL_BLOCKED' | 'SENSOR_FAULT';
}

export interface RepairWindowSuggestion {
  node_id: string;
  active_job_id: string;
  workload_type?: string | null;
  sla_tier?: string | null;
  interruptible: boolean;
  recommended_window_start_utc?: string | null;
  recommended_window_end_utc?: string | null;
  disruption_risk: 'ZERO_DISRUPTION' | 'LOW_IMPACT_CHECKPOINT' | 'PROTECTED_WAIT_FOR_END';
  plain_explanation: string;
}

export interface NodeFailureScoreResult {
  record_id: string;
  timestamp_utc: string;
  region: string;
  cluster_id: string;
  node_id: string;
  gpu_id: string;
  gpu_model: string;
  part_age_days: number;
  manufacturing_batch_id: string;
  is_lemon_batch: boolean;
  prior_repair_count: number;
  active_job_id: string;
  realtime_fault_prob: number;
  future_72h_fault_prob: number;
  predicted_realtime_verdict: 'PASS' | 'FAIL';
  predicted_failure_within_72h: number;
  guardrail_triggered: boolean;
  guardrail_reasons: string[];
  recommended_action: string;
  severity: SeverityType;
  repair_window: RepairWindowSuggestion;
  raw_telemetry: Record<string, number | string>;
  narrative: PlainEnglishNarrative;
  node_failure_risk_score?: number;
  clock_throttling_pct?: number;
  ecc_xid_error_rate?: number;
  nvlink_fabric_health_pct?: number;
  active_gpu_count?: number;
  node_gpu_count?: number;
  checkpoint_interval_min?: number;
  hourly_gpu_rate_usd?: number;
  gpu_hours_at_risk?: number;
  estimated_revenue_at_risk_usd?: number;
  goodput_at_risk_pct?: number;
  severity_tier?: 'HEALTHY' | 'WARNING' | 'HIGH_WARNING' | 'CRITICAL';
  tile_hex?: string;
  hitl_lock_state?: string;
  pending_hitl_action_id?: string | null;
  resolution_mode?: string;
  resolution_strategy?: string;
  assigned_rbac_role?: string;
  auto_resolved_at?: string;
  lifecycle_stage?: LifecycleStageType | null;
  lifecycle_progress?: string | null;
  lifecycle_just_restored?: boolean;
}

export interface RackBaselineSummary {
  rack_id: string;
  baseline_source: 'rack_id_specific' | 'gpu_model_and_cooling_arch' | 'fleet_fallback';
  sample_count: number;
  mean_gpu_core_temp_c: number;
  std_gpu_core_temp_c: number;
  mean_hbm_temp_c: number;
  std_hbm_temp_c: number;
  mean_tlimit_c: number;
  mean_cdu_flow_lpm: number;
  std_cdu_flow_lpm: number;
  mean_cdu_pressure_drop_kpa: number;
  mean_coolant_delta_t_c: number;
  mean_rack_power_kw: number;
  rack_power_cap_kw: number;
}

export interface PowerThermalEvaluationResult {
  record_id: string;
  timestamp_utc: string;
  region: string;
  cluster_id: string;
  rack_id: string;
  cdu_id: string;
  node_id: string;
  gpu_id: string;
  gpu_model: string;
  cooling_architecture: string;
  active_job_id: string;
  job_throttled_flag: string;
  hw_thermal_slowdown_flag: string;
  energy_kwh_per_gpu_hr: number;
  facility_pue: number;
  baseline_source: string;
  baseline_temp_zscore: number;
  baseline_flow_zscore: number;
  is_sensor_fault: boolean;
  sensor_fault_reasons: string[];
  is_real_thermal_emergency: boolean;
  thermal_emergency_reasons: string[];
  predicted_verdict: 'PASS' | 'FAIL';
  fault_class: string;
  urgency_level: string;
  severity: SeverityType;
  recommended_facility_action: string;
  read_only_guarantee: string;
  raw_telemetry: Record<string, number | string>;
  narrative: PlainEnglishNarrative;
  throttling_risk_score?: number;
  cooling_efficiency_pct?: number;
  projected_power_savings_kw?: number;
  projected_pue_delta?: number;
  goodput_preserved_pct?: number;
  estimated_revenue_protected_usd?: number;
  recommended_setpoint?: {
    pump_speed_delta_pct?: number;
    inlet_temp_trim_c?: number;
    workload_shift_pct?: number;
    summary?: string;
  };
  active_gpu_count?: number;
  rack_gpu_count?: number;
  severity_tier?: 'HEALTHY' | 'WARNING' | 'HIGH_WARNING' | 'CRITICAL';
  tile_hex?: string;
  hitl_lock_state?: string;
  pending_hitl_action_id?: string | null;
  resolution_mode?: string;
  resolution_strategy?: string;
  assigned_rbac_role?: string;
  auto_resolved_at?: string;
  lifecycle_stage?: LifecycleStageType | null;
  lifecycle_progress?: string | null;
  lifecycle_just_restored?: boolean;
}

export interface AlertOutboxItem {
  id?: number | null;
  tick_id: number;
  timestamp_utc: string;
  channel: 'webhook' | 'email';
  target: string;
  severity: SeverityType;
  rack_id: string;
  node_id: string;
  fault_classification: string;
  plain_summary: string;
  payload_json: Record<string, unknown>;
  status: string;
}

export interface PipelineStageStatus {
  stage_id: string;
  label_simple: string;
  label_architect: string;
  status: 'PASSED' | 'FAILED' | 'RETRIED_PASSED' | 'BLOCKED' | 'PENDING';
  detail: string;
}

export interface TestOrchestrationResult {
  run_id: string;
  timestamp_utc: string;
  region: string;
  cluster_id: string;
  node_id: string;
  gpu_id: string;
  gpu_model: string;
  nodes_tested: number;
  total_gpus_tested: number;
  lifecycle_stage: string;
  nccl_allreduce_busbw_gbps: number;
  nccl_target_busbw_gbps: number;
  nccl_efficiency_pct: number;
  ib_fabric_healthy_pct: number;
  burn_in_sdc_errors: number;
  retry_count: number;
  auto_retried: boolean;
  is_repeat_offender: boolean;
  quarantined_persisted: boolean;
  cluster_held: boolean;
  target_sla_hours: number;
  elapsed_bringup_hours: number;
  sla_status: string;
  node_failure_agent_verdict: 'PASS' | 'FAIL';
  power_thermal_agent_verdict: 'PASS' | 'FAIL';
  predicted_cluster_verdict: 'PASS' | 'FAIL';
  handoff_gate_status: string;
  orchestration_next_state: string;
  gate_failures: string[];
  stages: PipelineStageStatus[];
  raw_telemetry: Record<string, number | string>;
  narrative: PlainEnglishNarrative;
}

export interface QuarantineRecord {
  node_id: string;
  cluster_id: string;
  gpu_model: string;
  status: 'QUARANTINED' | 'CLUSTER_HELD' | 'CLEARED';
  failure_streak: number;
  total_failures: number;
  reason: string;
  plain_explanation: string;
  first_seen_at: string;
  last_updated_at: string;
}

export interface AutonomousDecision {
  id: number;
  tick_id: number;
  sim_timestamp_utc: string;
  agent_name:
    | 'node_failure_watchdog'
    | 'power_thermal_guardian'
    | 'test_orchestrator'
    | 'supervisor_correlator'
    | 'alert_triage_agent';
  entity_id: string;
  cluster_id: string;
  severity: SeverityType;
  verdict: string;
  plain_title: string;
  what_happened: string;
  everyday_analogy: string;
  why_it_matters: string;
  what_agent_did_automatically: string;
  narrative_verdict: string;
  technical_payload: Record<string, unknown>;
  created_at: string;
}

export interface EngineStatus {
  running: boolean;
  paused: boolean;
  speed_multiplier: number;
  tick_interval_sec: number;
  current_tick: number;
  max_ticks: number;
  sim_timestamp_utc: string;
  fleet_health_score: number;
  total_nodes: number;
  healthy_nodes: number;
  warning_nodes: number;
  critical_nodes: number;
  quarantined_nodes_count: number;
  cluster_held_nodes_count: number;
  active_alerts_count: number;
  last_tick_duration_ms: number;
}

export interface NodeHeatmapTile {
  node_id: string;
  short_id?: string;
  cluster_id: string;
  rack_id: string;
  gpu_model: string;
  severity: SeverityType;
  color: 'green' | 'amber' | 'red';
  severity_tier?: 'HEALTHY' | 'WARNING' | 'HIGH_WARNING' | 'CRITICAL';
  tile_hex?: string;
  future_72h_prob: number;
  node_failure_risk_score?: number;
  ecc_xid_error_rate?: number;
  nvlink_fabric_health_pct?: number;
  clock_throttling_pct?: number;
  xid_error_code: number;
  hbm_remapped_rows?: number;
  pcie_replay_per_min?: number;
  ib_port_rate_gbps?: number;
  active_job_id?: string;
  active_gpu_count?: number;
  estimated_revenue_at_risk_usd?: number;
  gpu_hours_at_risk?: number;
  quarantine_status: string;
  hitl_lock_state?: string;
  pending_hitl_action_id?: string | null;
  plain_status: string;
  lifecycle_stage?: LifecycleStageType | null;
  lifecycle_progress?: string | null;
  lifecycle_just_restored?: boolean;
}

export interface RackHeatmapTile {
  rack_id: string;
  short_id?: string;
  cluster_id: string;
  cdu_id: string;
  cooling_architecture: string;
  severity: SeverityType;
  color: 'green' | 'amber' | 'red';
  severity_tier?: 'HEALTHY' | 'WARNING' | 'HIGH_WARNING' | 'CRITICAL';
  tile_hex?: string;
  is_sensor_fault: boolean;
  peak_temp_c?: number;
  hbm_memory_temp_c: number;
  gpu_core_temp_c?: number;
  thermal_margin_tlimit_c: number;
  cdu_flow_rate_lpm?: number;
  rack_power_draw_kw: number;
  rack_power_cap_kw: number;
  facility_pue?: number;
  throttling_risk_score?: number;
  cooling_efficiency_pct?: number;
  projected_power_savings_kw?: number;
  goodput_preserved_pct?: number;
  estimated_revenue_protected_usd?: number;
  recommended_setpoint?: Record<string, unknown>;
  active_gpu_count?: number;
  hitl_lock_state?: string;
  pending_hitl_action_id?: string | null;
  plain_status: string;
  lifecycle_stage?: LifecycleStageType | null;
  lifecycle_progress?: string | null;
  lifecycle_just_restored?: boolean;
}

export interface IncidentHeatmapTile {
  entity_id: string;
  short_id: string;
  cluster_id: string;
  incident_id?: string | null;
  incident_severity: 'OK' | 'P1' | 'P2' | 'P3' | 'P4';
  blast_radius_scope: string;
  revenue_burn_usd_per_min: number;
  estimated_revenue_at_risk_usd: number;
  gpu_hours_saved: number;
  mttr_minutes: number;
  containment_status: 'NOMINAL' | 'ACTIVE' | 'PENDING_HITL' | 'CONTAINED';
  active_gpu_count: number;
  hitl_lock_state: string;
  pending_hitl_action_id?: string | null;
  severity_tier: 'HEALTHY' | 'WARNING' | 'HIGH_WARNING' | 'CRITICAL';
  tile_hex: string;
  plain_status: string;
}

export interface HITLAction {
  action_id: string;
  tick_id: number;
  agent_name: string;
  entity_type: 'node' | 'rack' | 'incident' | string;
  entity_id: string;
  cluster_id: string;
  action_type: string;
  severity: string;
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXECUTED';
  proposed_payload_json: Record<string, unknown>;
  estimated_revenue_protected_usd: number;
  gpu_hours_saved: number;
  goodput_preserved_pct: number;
  rationale_summary: string;
  llm_diagnosis_json: Record<string, unknown>;
  requested_at: string;
  decided_by: string;
  decided_at?: string | null;
  decision_notes: string;
  executed_at?: string | null;
  execution_result: string;
}

export interface HITLQueueOverview {
  pending_count: number;
  approved_count: number;
  executed_count: number;
  rejected_count: number;
  total_revenue_protected_usd: number;
  total_gpu_hours_saved: number;
  actions: HITLAction[];
}

export interface NodeDiagnosticResponse {
  node_id: string;
  node_failure_risk_score: number;
  estimated_revenue_at_risk_usd: number;
  gpu_hours_at_risk: number;
  plain_diagnosis: string;
  if_ignored_impact: string;
  recommended_hitl_action: string;
  used_llm: boolean;
  provider: string;
  model: string;
}

export interface CoolingSynthesisResponse {
  rack_id: string;
  throttling_risk_score: number;
  projected_power_savings_kw: number;
  goodput_preserved_pct: number;
  estimated_revenue_protected_usd: number;
  thermal_trend_summary: string;
  operational_tradeoff: string;
  proposed_setpoint: Record<string, unknown>;
  used_llm: boolean;
  provider: string;
  model: string;
}

export interface DiagnosticCheckItem {
  check_name: string;
  status: 'PASS' | 'WARN' | 'FAIL';
  detail: string;
}

export interface IncidentBriefResponse {
  incident_id: string;
  blast_radius_scope: string;
  revenue_burn_usd_per_min: number;
  estimated_revenue_at_risk_usd: number;
  gpu_hours_saved: number;
  diagnostic_checks: DiagnosticCheckItem[];
  root_cause_hypothesis: string;
  blast_radius_summary: string;
  remediation_runbook: string[];
  executive_summary: string;
  used_llm: boolean;
  provider: string;
  model: string;
}

export interface ClusterGoodputThroughputPoint {
  cluster_id: string;
  throughput_pct: number;
  goodput_pct: number;
  efficiency_gap_pct: number;
  nccl_busbw_gbps: number;
  target_busbw_gbps: number;
  throttled_racks: number;
  at_risk_nodes: number;
  top_straggler_node?: string | null;
  top_straggler_reason?: string;
}

export interface FleetGoodputHistoryPoint {
  tick_id: number;
  label: string;
  throughput_pct: number;
  goodput_pct: number;
  waste_gap_pct: number;
}

export interface DashboardOverview {
  engine: EngineStatus;
  cluster_health_score: number;
  rack_heatmap: RackHeatmapTile[];
  node_heatmap: NodeHeatmapTile[];
  incident_heatmap?: IncidentHeatmapTile[];
  incident_node_heatmap?: IncidentHeatmapTile[];
  pending_hitl_actions?: HITLAction[];
  recent_decisions: AutonomousDecision[];
  active_quarantines: QuarantineRecord[];
  recent_alerts: AlertOutboxItem[];
  goodput_throughput_comparison?: ClusterGoodputThroughputPoint[];
  goodput_throughput_history?: FleetGoodputHistoryPoint[];
  kpi_summary: {
    bringup_pass_rate_pct: number;
    avg_energy_kwh_per_gpu_hr: number;
    avg_cooling_efficiency_pct?: number;
    total_power_savings_kw?: number;
    throttled_jobs_active: number;
    sensor_faults_isolated: number;
    at_risk_72h_nodes: number;
    active_incidents?: number;
    critical_incidents?: number;
    noise_reduction_pct?: number;
    duplicate_alerts_suppressed?: number;
    invoices_with_exceptions?: number;
    potential_revenue_leakage?: string;
    potential_customer_overbilling?: string;
    billing_reconciliation_accuracy_pct?: number;
    total_revenue_at_risk_usd?: number;
    total_revenue_protected_usd?: number;
    live_revenue_burn_usd_per_min?: number;
    total_gpu_hours_saved?: number;
    pending_hitl_count?: number;
  };
}

export interface MLBacktestMetrics {
  model_name: string;
  target: string;
  train_rows: number;
  val_rows: number;
  test_rows: number;
  train_time_range: string;
  test_time_range: string;
  precision: number;
  recall: number;
  f1: number;
  roc_auc: number;
  pr_auc: number;
  brier_score: number;
  top_features: { feature: string; importance: number }[];
}

export interface SystemReport {
  generated_at: string;
  engine_status: EngineStatus;
  ml_metrics: MLBacktestMetrics[];
  throttling_impact: {
    total_pt_readings: number;
    throttled_readings: number;
    throttled_pct: number;
    top_fault_causes: Record<string, number>;
  };
  energy_efficiency: {
    fleet_avg_kwh_per_gpu_hr: number;
    fleet_avg_pue: number;
    by_cooling_architecture: Record<string, number>;
    by_gpu_model: Record<string, number>;
  };
  cluster_readiness: {
    overall_pass_rate_pct: number;
    total_runs_evaluated: number;
    pass_rate_by_gpu_model_pct: Record<string, number>;
    sla_breakdown: Record<string, number>;
  };
  quarantine_summary: QuarantineRecord[];
  recent_decisions: AutonomousDecision[];
}

export type LLMProviderType = 'groq' | 'openai_corporate';

export interface LLMConfig {
  provider: LLMProviderType;
  base_url: string;
  model: string;
  bypass_ssl: boolean;
  has_api_key: boolean;
  api_key_preview: string;
  source: 'ui_override' | 'env' | 'unconfigured';
  effective_mode: 'LIVE_LLM' | 'DETERMINISTIC_FALLBACK';
}

export interface LLMTestResponse {
  ok: boolean;
  provider: string;
  base_url: string;
  model: string;
  bypass_ssl: boolean;
  latency_ms: number;
  reply_preview: string;
  error?: string | null;
}

export interface CopilotAskResponse {
  answer: string;
  used_llm: boolean;
  provider: string;
  model: string;
  ssl_bypassed: boolean;
  grounded_tick: number;
  sim_timestamp_utc: string;
}

export interface ExecutiveBriefResponse {
  brief_markdown: string;
  used_llm: boolean;
  provider: string;
  model: string;
  ssl_bypassed: boolean;
  generated_at: string;
}

export interface QuarantineAIReviewResponse {
  node_id: string;
  summary: string;
  verification_checklist: string[];
  used_llm: boolean;
  provider: string;
  model: string;
  ssl_bypassed: boolean;
}

// ===========================================================================
// AGENT 4: Alert Triage Agent Types
// ===========================================================================
export type IncidentSeverity = 'P1' | 'P2' | 'P3' | 'P4';

export interface NormalizedAlert {
  alert_id: string;
  event_id: string;
  fingerprint: string;
  timestamp: string;
  cluster_id: string;
  rack_id: string;
  node_id: string;
  gpu_id: string;
  cdu_id: string;
  source_agent: string;
  source_system: string;
  alert_type: string;
  alert_category: string;
  metric_name: string;
  observed_value: number;
  threshold_value: number;
  severity: IncidentSeverity;
  alert_message: string;
  active_job_id: string;
  job_throttled_flag: string;
  event_status: string;
  correlation_group_id: string;
  incident_id?: string | null;
}

export interface IncidentRecord {
  incident_id: string;
  cluster_id: string;
  rack_id: string;
  node_id: string;
  root_cause_category: string;
  root_cause_description: string;
  confidence_score: number;
  first_detected_at: string;
  resolved_at: string;
  incident_severity: IncidentSeverity;
  affected_gpu_count: number;
  affected_node_count: number;
  affected_job_count: number;
  customer_impact: string;
  downtime_minutes: number;
  resolution_status: string;
  resolution_action: string;
  assigned_team: string;
  assigned_owner: string;
  runbook_id: string;
  recurrence_flag: boolean;
  requires_human_approval: boolean;
  suppressed_duplicate_count: number;
  correlated_alert_count: number;
  plain_explanation: string;
  blast_radius_scope?: string;
  revenue_burn_usd_per_min?: number;
  estimated_revenue_at_risk_usd?: number;
  gpu_hours_saved?: number;
  hitl_lock_state?: string;
  pending_hitl_action_id?: string | null;
  resolution_mode?: string;
  resolution_strategy?: string;
  assigned_rbac_role?: string;
  auto_resolved_at?: string;
  lifecycle_stage?: LifecycleStageType | null;
  lifecycle_progress?: string | null;
  lifecycle_just_restored?: boolean;
}

export interface RepairTicket {
  ticket_id: string;
  incident_id: string;
  title: string;
  description: string;
  severity: IncidentSeverity;
  affected_resources: string;
  root_cause: string;
  evidence: string;
  recommended_action: string;
  assigned_team: string;
  assigned_owner: string;
  runbook_id: string;
  sla_target_minutes: number;
  ticket_created_at: string;
  ticket_status: string;
  acknowledgement_time: string;
  acknowledged_by: string;
  resolution_time: string;
  resolution_action: string;
  escalation_flag: boolean;
  sla_breach_flag: boolean;
  external_itsm_system: string;
  external_ticket_confirmed: boolean;
  resolution_mode?: string;
  resolution_strategy?: string;
  assigned_rbac_role?: string;
  completed_by?: string;
}

export interface RunbookRecord {
  runbook_id: string;
  fault_category: string;
  alert_type: string;
  severity: string;
  diagnostic_steps: string;
  recommended_action: string;
  escalation_team: string;
  escalation_condition: string;
  requires_human_approval: boolean;
}

export interface ResourceOwnershipRecord {
  owner_id: string;
  team_name: string;
  cluster_id: string;
  rack_id: string;
  node_id: string;
  region: string;
  responsibility_type: string;
  escalation_contact: string;
  shift_information: string;
}

export interface AlertCorrelationRecord {
  correlation_group_id: string;
  incident_id: string;
  cluster_id: string;
  rack_id: string;
  cdu_id: string;
  correlation_rule: string;
  alert_count: number;
  suppressed_count: number;
  evidence_summary: string;
}

export interface AlertTriageKPIs {
  total_alerts: number;
  active_incidents: number;
  critical_incidents: number;
  duplicate_alerts_suppressed: number;
  alerts_grouped_into_incidents: number;
  unacknowledged_incidents: number;
  mean_time_to_acknowledge_min: number;
  mean_time_to_resolve_min: number;
  noise_reduction_pct: number;
  escalated_tickets: number;
  recurring_incidents: number;
  live_revenue_burn_usd_per_min?: number;
  total_revenue_at_risk_usd?: number;
  total_gpu_hours_saved?: number;
  pending_hitl_count?: number;
  ai_auto_resolved_tickets?: number;
  manual_rbac_tickets?: number;
  ai_auto_resolution_rate_pct?: number;
  compute_sre_open_tickets?: number;
  facilities_ops_open_tickets?: number;
  auto_resolution_breakdown?: Record<string, number>;
}

export interface AlertTriageOverview {
  tick_id: number;
  sim_timestamp_utc: string;
  kpis: AlertTriageKPIs;
  recent_alerts: NormalizedAlert[];
  active_incidents: IncidentRecord[];
  open_tickets: RepairTicket[];
  correlations: AlertCorrelationRecord[];
  runbooks: RunbookRecord[];
  ownership: ResourceOwnershipRecord[];
}

export interface IncidentDetailResponse {
  incident: IncidentRecord;
  alerts: NormalizedAlert[];
  tickets: RepairTicket[];
  runbook?: RunbookRecord | null;
  ownership: ResourceOwnershipRecord[];
  correlation?: AlertCorrelationRecord | null;
  evidence: Record<string, unknown>[];
}

// ===========================================================================
// AGENT 5: Usage Billing Validation Agent Types
// ===========================================================================
export interface CustomerRecord {
  customer_id: string;
  customer_name: string;
  customer_segment: string;
  region: string;
  billing_currency: string;
  billing_status: string;
}

export interface CustomerContract {
  contract_id: string;
  customer_id: string;
  contract_start_date: string;
  contract_end_date: string;
  contract_status: string;
  committed_gpu_count: number;
  gpu_model: string;
  cluster_id: string;
  billing_model: string;
  contracted_hourly_rate: string;
  minimum_commitment: string;
  overage_rate: string;
  reserved_capacity: number;
  billing_cycle: string;
  sla_tier: string;
  payment_terms: string;
}

export interface GPUUsageRecord {
  usage_record_id: string;
  customer_id: string;
  contract_id: string;
  cluster_id: string;
  rack_id: string;
  node_id: string;
  gpu_id: string;
  active_job_id: string;
  gpu_model: string;
  usage_start_time: string;
  usage_end_time: string;
  allocated_gpu_hours: string;
  actual_gpu_hours: string;
  billable_gpu_hours: string;
  utilization_percentage: number;
  usage_status: string;
  metering_source: string;
  metering_timestamp: string;
  billing_period: string;
}

export interface DraftInvoice {
  invoice_id: string;
  customer_id: string;
  contract_id: string;
  billing_period_start: string;
  billing_period_end: string;
  invoice_date: string;
  due_date: string;
  invoice_status: string;
  total_gpu_usage_charges: string;
  total_reserved_capacity_charges: string;
  total_overage_charges: string;
  total_sla_credits: string;
  total_prepaid_adjustments: string;
  tax_amount: string;
  invoice_total: string;
  currency: string;
}

export interface InvoiceLineItem {
  invoice_line_id: string;
  invoice_id: string;
  customer_id: string;
  contract_id: string;
  gpu_model: string;
  charge_type: string;
  usage_record_reference: string;
  quantity: string;
  unit: string;
  unit_rate: string;
  line_amount: string;
  billing_period: string;
  description: string;
}

export interface PrepaymentTransaction {
  transaction_id: string;
  customer_id: string;
  contract_id: string;
  transaction_date: string;
  transaction_type: string;
  transaction_amount: string;
  currency: string;
  opening_balance: string;
  closing_balance: string;
  applied_invoice_id: string;
  transaction_reference: string;
  transaction_status: string;
}

export interface SLACreditRecord {
  sla_credit_id: string;
  customer_id: string;
  contract_id: string;
  incident_id: string;
  cluster_id: string;
  affected_job_id: string;
  incident_start_time: string;
  incident_end_time: string;
  service_downtime_minutes: number;
  sla_threshold: string;
  credit_percentage: string;
  eligible_credit_amount: string;
  approved_credit_amount: string;
  credit_status: string;
  linked_invoice_id: string;
}

export interface BillingException {
  exception_id: string;
  invoice_id: string;
  customer_id: string;
  contract_id: string;
  billing_period: string;
  exception_code: string;
  financial_impact_class: string;
  expected_amount: string;
  draft_amount: string;
  discrepancy_amount: string;
  discrepancy_percentage: string;
  currency: string;
  validation_status: string;
  approval_status: string;
  technical_reason: string;
  simple_explanation: string;
  recommended_correction: string;
  provenance_json: Record<string, unknown>;
  audit_reference: string;
}

export interface BillingApprovalAudit {
  id: number;
  exception_id: string;
  invoice_id: string;
  user_id: number;
  user_email: string;
  user_role: string;
  decision: 'APPROVED' | 'REJECTED';
  original_exception_json: Record<string, unknown>;
  comments: string;
  decided_at: string;
}

export interface InvoiceValidationLineComparison {
  charge_type: string;
  draft_amount: string;
  expected_amount: string;
  difference: string;
  note: string;
}

export interface InvoiceValidationResult {
  invoice: DraftInvoice;
  customer: CustomerRecord;
  contract: CustomerContract;
  validation_status: 'VALIDATED' | 'EXCEPTION' | 'REVIEW_REQUIRED';
  expected_amount: string;
  draft_amount: string;
  discrepancy_amount: string;
  discrepancy_percentage: string;
  line_items: InvoiceLineItem[];
  line_comparisons: InvoiceValidationLineComparison[];
  exceptions: BillingException[];
  calculation_breakdown: Record<string, unknown>;
  recommended_correction: string;
  requires_finance_approval: boolean;
  audit_reference: string;
  sla_credits: SLACreditRecord[];
  prepayments: PrepaymentTransaction[];
}

export interface BillingReconciliationRun {
  run_id: string;
  tick_id: number;
  trigger_reason: string;
  invoices_checked: number;
  validated_count: number;
  exception_count: number;
  review_required_count: number;
  total_revenue_leakage: string;
  total_customer_overbilling: string;
  accuracy_vs_ground_truth_pct: number;
  created_at: string;
}

export interface UsageBillingKPIs {
  total_customers: number;
  active_contracts: number;
  invoices_validated: number;
  invoices_with_exceptions: number;
  potential_revenue_leakage: string;
  potential_customer_overbilling: string;
  total_prepayment_balances: string;
  missing_sla_credits_amount: string;
  billing_reconciliation_accuracy_pct: number;
}

export interface TriageAuditLogItem {
  id: number;
  audit_id: string;
  cluster_id: string;
  rack_id: string;
  node_id: string;
  alert_id: string;
  incident_id: string;
  ticket_id: string;
  event_type: string;
  actor_type: string;
  actor_id: string;
  actor_role: string;
  previous_state: string;
  new_state: string;
  resolution_mode: string;
  resolution_strategy: string;
  assigned_rbac_role: string;
  summary: string;
  details_json: string;
  timestamp_utc: string;
  created_at: string;
}

export interface MLFeedbackSample {
  id: number;
  feedback_id: string;
  captured_at: string;
  timestamp_utc: string;
  cluster_id: string;
  node_id: string;
  gpu_id: string;
  gpu_model: string;
  xid_error_code: number;
  source_event_type: string;
  source_ref_id: string;
  resolution_strategy: string;
  operator_verdict: string;
  verified_y_realtime: number;
  verified_y_72h: number;
  prior_verified_fault_fixes: number;
  prior_false_positive_clears: number;
  sample_weight: number;
  consumed_in_version: string;
  notes: string;
}

export interface MLModelVersion {
  id: number;
  version_tag: string;
  trigger_reason: string;
  training_rows_count: number;
  feedback_rows_count: number;
  realtime_f1: number;
  realtime_roc_auc: number;
  future_72h_f1: number;
  future_72h_roc_auc: number;
  promotion_status: string;
  is_active: boolean;
  notes: string;
  created_at: string;
}

export interface MLSelfLearningStatus {
  active_version: string;
  unconsumed_feedback_count: number;
  retrain_threshold: number;
  total_feedback_samples: number;
  confirmed_fault_samples: number;
  false_positive_samples: number;
  auto_retrain_enabled: boolean;
  versions: MLModelVersion[];
  recent_feedback: MLFeedbackSample[];
}

export type LifecycleStageType =
  | 'ALERT_RAISED'
  | 'REMEDIATING'
  | 'BENCHMARK_TESTING'
  | 'RESOLVED'
  | 'MANUAL_INTERVENTION_NEEDED';

export interface LifecycleBenchmarkResult {
  test_id: string;
  test_name: string;
  tool_command: string;
  target_benchmark: string;
  measured_value: string;
  status: 'PENDING' | 'RUNNING' | 'PASS' | 'FAIL';
  passed?: boolean | null;
  detail: string;
}

export interface LifecycleStageEvent {
  stage: LifecycleStageType;
  timestamp_utc: string;
  title: string;
  detail: string;
  narrative: string;
}

export interface EntityLifecycleState {
  lifecycle_id: string;
  entity_id: string;
  entity_type: string;
  cluster_id: string;
  rack_id: string;
  gpu_model: string;
  scenario_kind: string;
  stage: LifecycleStageType;
  lock_active: boolean;
  just_restored: boolean;
  alert_type: string;
  alert_metric: string;
  alert_observed: string;
  alert_threshold: string;
  active_gpu_count: number;
  revenue_at_risk_usd_per_min: number;
  estimated_revenue_protected_usd: number;
  gpu_hours_saved: number;
  remediation_action: string;
  benchmarks_passed_count: number;
  benchmarks_total_count: number;
  benchmark_results_json: LifecycleBenchmarkResult[];
  stage_narratives_json: Record<string, string>;
  stage_timeline_json: LifecycleStageEvent[];
  final_outcome_brief: string;
  next_human_step: string;
  escalation_ticket_id: string;
  hitl_action_id: string;
  human_decision: string;
  used_llm: boolean;
  provider: string;
  model: string;
  started_at: string;
  updated_at: string;
}

export interface UsageBillingOverview {
  tick_id: number;
  sim_timestamp_utc: string;
  kpis: UsageBillingKPIs;
  recent_invoices: DraftInvoice[];
  exceptions: BillingException[];
  reconciliation_runs: BillingReconciliationRun[];
  approval_audit: BillingApprovalAudit[];
}

export interface TriageNodeTargetItem {
  node_id: string;
  cluster_id: string;
  rack_id: string;
  gpu_model: string;
  gpu_count: number;
  live_severity: string;
  lifecycle_stage?: string | null;
  open_incident_count: number;
}

export interface TriageTopologyTargetsResponse {
  clusters: string[];
  nodes: TriageNodeTargetItem[];
}
