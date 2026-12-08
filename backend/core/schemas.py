"""Pydantic v2 contracts shared across ML, agents, orchestrator, and REST/WS API."""

from datetime import datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


RoleType = Literal[
    "viewer",
    "operator",
    "compute_sre",
    "facilities_ops",
    "admin",
    "finance",
]
VerdictType = Literal["PASS", "FAIL"]
SeverityType = Literal["OK", "WARNING", "CRITICAL", "SENSOR_FAULT"]


# ---------------------------------------------------------------------------
# Auth Schemas
# ---------------------------------------------------------------------------
class SignUpRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=8, max_length=128)
    role: RoleType = Field(default="operator")


class SignInRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class UserProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: RoleType
    is_active: bool
    created_at: datetime


class AuthTokensResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user: UserProfile


# ---------------------------------------------------------------------------
# Plain-English Explainability Contract (15-Year-Old First-Class UX)
# ---------------------------------------------------------------------------
class PlainEnglishNarrative(BaseModel):
    plain_title: str
    what_happened: str
    everyday_analogy: str
    why_it_matters: str
    what_agent_did_automatically: str
    verdict: Literal["HEALTHY", "WATCH", "ACTION_TAKEN", "CRITICAL_BLOCKED", "SENSOR_FAULT"]


# ---------------------------------------------------------------------------
# Agent 1: Node Failure Predictor
# ---------------------------------------------------------------------------
class RepairWindowSuggestion(BaseModel):
    node_id: str
    active_job_id: str
    workload_type: Optional[str] = None
    sla_tier: Optional[str] = None
    interruptible: bool = True
    recommended_window_start_utc: Optional[str] = None
    recommended_window_end_utc: Optional[str] = None
    disruption_risk: Literal["ZERO_DISRUPTION", "LOW_IMPACT_CHECKPOINT", "PROTECTED_WAIT_FOR_END"]
    plain_explanation: str


class NodeFailureScoreResult(BaseModel):
    record_id: str
    timestamp_utc: str
    region: str
    cluster_id: str
    node_id: str
    gpu_id: str
    gpu_model: str
    part_age_days: int
    manufacturing_batch_id: str
    is_lemon_batch: bool
    prior_repair_count: int
    active_job_id: str
    realtime_fault_prob: float = Field(ge=0.0, le=1.0)
    future_72h_fault_prob: float = Field(ge=0.0, le=1.0)
    predicted_realtime_verdict: VerdictType
    predicted_failure_within_72h: int = Field(ge=0, le=1)
    guardrail_triggered: bool
    guardrail_reasons: list[str] = Field(default_factory=list)
    recommended_action: str
    severity: SeverityType
    repair_window: RepairWindowSuggestion
    raw_telemetry: dict[str, Any]
    narrative: PlainEnglishNarrative
    # Phase 2/3 Upgrade: Deterministic risk score, revenue-at-risk & HITL gating
    node_failure_risk_score: float = Field(default=0.0, ge=0.0, le=100.0)
    clock_throttling_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    ecc_xid_error_rate: float = 0.0
    nvlink_fabric_health_pct: float = 100.0
    active_gpu_count: int = 0
    node_gpu_count: int = 8
    checkpoint_interval_min: int = 30
    hourly_gpu_rate_usd: float = 2.44
    gpu_hours_at_risk: float = 0.0
    estimated_revenue_at_risk_usd: float = 0.0
    goodput_at_risk_pct: float = 0.0
    severity_tier: str = "HEALTHY"
    tile_hex: str = "#2EC48B"
    hitl_lock_state: str = "NONE"
    pending_hitl_action_id: Optional[str] = None
    lifecycle_stage: Optional[str] = None
    lifecycle_progress: Optional[str] = None
    lifecycle_just_restored: bool = False


# ---------------------------------------------------------------------------
# Agent 2: Power & Thermal Guardian (Strictly Read-Only Alerting)
# ---------------------------------------------------------------------------
class RackBaselineSummary(BaseModel):
    rack_id: str
    baseline_source: Literal[
        "rack_id_specific",
        "gpu_model_and_cooling_arch",
        "fleet_fallback",
    ]
    sample_count: int
    mean_gpu_core_temp_c: float
    std_gpu_core_temp_c: float
    mean_hbm_temp_c: float
    std_hbm_temp_c: float
    mean_tlimit_c: float
    mean_cdu_flow_lpm: float
    std_cdu_flow_lpm: float
    mean_cdu_pressure_drop_kpa: float
    mean_coolant_delta_t_c: float
    mean_rack_power_kw: float
    rack_power_cap_kw: float


class AlertOutboxItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[int] = None
    tick_id: int
    timestamp_utc: str
    channel: Literal["webhook", "email"]
    target: str
    severity: SeverityType
    rack_id: str
    node_id: str
    fault_classification: str
    plain_summary: str
    payload_json: dict[str, Any]
    status: Literal["DISPATCHED_SIMULATED", "DELIVERED", "FAILED"] = "DISPATCHED_SIMULATED"


class PowerThermalEvaluationResult(BaseModel):
    record_id: str
    timestamp_utc: str
    region: str
    cluster_id: str
    rack_id: str
    cdu_id: str
    node_id: str
    gpu_id: str
    gpu_model: str
    cooling_architecture: str
    active_job_id: str
    job_throttled_flag: str
    hw_thermal_slowdown_flag: str
    energy_kwh_per_gpu_hr: float
    facility_pue: float
    baseline_source: str
    baseline_temp_zscore: float
    baseline_flow_zscore: float
    is_sensor_fault: bool
    sensor_fault_reasons: list[str] = Field(default_factory=list)
    is_real_thermal_emergency: bool
    thermal_emergency_reasons: list[str] = Field(default_factory=list)
    predicted_verdict: VerdictType
    fault_class: str
    urgency_level: str
    severity: SeverityType
    recommended_facility_action: str
    read_only_guarantee: str = "READ_ONLY_OBSERVE_AND_ALERT_ONLY"
    raw_telemetry: dict[str, Any]
    narrative: PlainEnglishNarrative
    # Phase 2/3 Upgrade: Throttling risk score, cooling savings, setpoint proposal & HITL
    throttling_risk_score: float = Field(default=0.0, ge=0.0, le=100.0)
    cooling_efficiency_pct: float = 95.0
    projected_power_savings_kw: float = 0.0
    projected_pue_delta: float = 0.0
    goodput_preserved_pct: float = 0.0
    estimated_revenue_protected_usd: float = 0.0
    recommended_setpoint: dict[str, Any] = Field(default_factory=dict)
    active_gpu_count: int = 0
    rack_gpu_count: int = 8
    severity_tier: str = "HEALTHY"
    tile_hex: str = "#2EC48B"
    hitl_lock_state: str = "NONE"
    pending_hitl_action_id: Optional[str] = None
    lifecycle_stage: Optional[str] = None
    lifecycle_progress: Optional[str] = None
    lifecycle_just_restored: bool = False


# ---------------------------------------------------------------------------
# Agent 3: Bring-Up Test Orchestrator
# ---------------------------------------------------------------------------
class PipelineStageStatus(BaseModel):
    stage_id: str
    label_simple: str
    label_architect: str
    status: Literal["PASSED", "FAILED", "RETRIED_PASSED", "BLOCKED", "PENDING"]
    detail: str


class TestOrchestrationResult(BaseModel):
    run_id: str
    timestamp_utc: str
    region: str
    cluster_id: str
    node_id: str
    gpu_id: str
    gpu_model: str
    nodes_tested: int
    total_gpus_tested: int
    lifecycle_stage: str
    nccl_allreduce_busbw_gbps: float
    nccl_target_busbw_gbps: float
    nccl_efficiency_pct: float
    ib_fabric_healthy_pct: float
    burn_in_sdc_errors: int
    retry_count: int
    auto_retried: bool
    is_repeat_offender: bool
    quarantined_persisted: bool
    cluster_held: bool
    target_sla_hours: float
    elapsed_bringup_hours: float
    sla_status: str
    node_failure_agent_verdict: VerdictType
    power_thermal_agent_verdict: VerdictType
    predicted_cluster_verdict: VerdictType
    handoff_gate_status: str
    orchestration_next_state: str
    gate_failures: list[str] = Field(default_factory=list)
    stages: list[PipelineStageStatus] = Field(default_factory=list)
    raw_telemetry: dict[str, Any]
    narrative: PlainEnglishNarrative


# ---------------------------------------------------------------------------
# Quarantine & Decision Audit Logs & Orchestrator Tick
# ---------------------------------------------------------------------------
class QuarantineRecordSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    node_id: str
    cluster_id: str
    gpu_model: str
    status: Literal["QUARANTINED", "CLUSTER_HELD", "CLEARED"]
    failure_streak: int
    total_failures: int
    reason: str
    plain_explanation: str
    first_seen_at: datetime
    last_updated_at: datetime


class AutonomousDecisionSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tick_id: int
    sim_timestamp_utc: str
    agent_name: Literal[
        "node_failure_watchdog",
        "power_thermal_guardian",
        "test_orchestrator",
        "supervisor_correlator",
        "alert_triage_agent",
        "usage_billing_validator",
    ]
    entity_id: str
    cluster_id: str
    severity: SeverityType
    verdict: str
    plain_title: str
    what_happened: str
    everyday_analogy: str
    why_it_matters: str
    what_agent_did_automatically: str
    narrative_verdict: str
    technical_payload: dict[str, Any]
    created_at: datetime


class EngineControlRequest(BaseModel):
    action: Literal["pause", "resume", "set_speed", "step_once", "reset_replay"]
    speed_multiplier: Optional[float] = Field(default=None, ge=0.25, le=10.0)


class EngineStatusResponse(BaseModel):
    running: bool
    paused: bool
    speed_multiplier: float
    tick_interval_sec: float
    current_tick: int
    max_ticks: int
    sim_timestamp_utc: str
    fleet_health_score: float
    total_nodes: int
    healthy_nodes: int
    warning_nodes: int
    critical_nodes: int
    quarantined_nodes_count: int
    cluster_held_nodes_count: int
    active_alerts_count: int
    last_tick_duration_ms: float


class DashboardOverviewResponse(BaseModel):
    engine: EngineStatusResponse
    cluster_health_score: float
    rack_heatmap: list[dict[str, Any]]
    node_heatmap: list[dict[str, Any]]
    incident_heatmap: list[dict[str, Any]] = Field(default_factory=list)
    incident_node_heatmap: list[dict[str, Any]] = Field(default_factory=list)
    pending_hitl_actions: list[dict[str, Any]] = Field(default_factory=list)
    recent_decisions: list[AutonomousDecisionSchema]
    active_quarantines: list[QuarantineRecordSchema]
    recent_alerts: list[AlertOutboxItem]
    kpi_summary: dict[str, Any]
    goodput_throughput_comparison: list[dict[str, Any]] = Field(default_factory=list)
    goodput_throughput_history: list[dict[str, Any]] = Field(default_factory=list)


class MLBacktestMetricsResponse(BaseModel):
    model_name: str
    target: str
    train_rows: int
    val_rows: int
    test_rows: int
    train_time_range: str
    test_time_range: str
    precision: float
    recall: float
    f1: float
    roc_auc: float
    pr_auc: float
    brier_score: float
    top_features: list[dict[str, Any]]


class SystemReportResponse(BaseModel):
    generated_at: datetime
    engine_status: EngineStatusResponse
    ml_metrics: list[MLBacktestMetricsResponse]
    throttling_impact: dict[str, Any]
    energy_efficiency: dict[str, Any]
    cluster_readiness: dict[str, Any]
    quarantine_summary: list[QuarantineRecordSchema]
    recent_decisions: list[AutonomousDecisionSchema]
    alert_triage_summary: dict[str, Any] = Field(default_factory=dict)
    usage_billing_summary: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# LLM Configuration, Copilot, Executive Brief & Quarantine AI Review
# ---------------------------------------------------------------------------
LLMProviderType = Literal["groq", "openai_corporate"]


class LLMConfigResponse(BaseModel):
    provider: LLMProviderType
    base_url: str
    model: str
    bypass_ssl: bool
    has_api_key: bool
    api_key_preview: str = ""
    source: Literal["ui_override", "env", "unconfigured"]
    effective_mode: Literal["LIVE_LLM", "DETERMINISTIC_FALLBACK"]


class LLMConfigUpdateRequest(BaseModel):
    provider: LLMProviderType = "groq"
    api_key: Optional[str] = Field(default=None, max_length=512)
    base_url: str = Field(min_length=8, max_length=512)
    model: str = Field(min_length=2, max_length=128)
    bypass_ssl: bool = False


class LLMTestRequest(BaseModel):
    provider: Optional[LLMProviderType] = None
    api_key: Optional[str] = Field(default=None, max_length=512)
    base_url: Optional[str] = Field(default=None, max_length=512)
    model: Optional[str] = Field(default=None, max_length=128)
    bypass_ssl: Optional[bool] = None


class LLMTestResponse(BaseModel):
    ok: bool
    provider: str
    base_url: str
    model: str
    bypass_ssl: bool
    latency_ms: float
    reply_preview: str = ""
    error: Optional[str] = None


class CopilotMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class CopilotAskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1200)
    history: list[CopilotMessage] = Field(default_factory=list)


class CopilotAskResponse(BaseModel):
    answer: str
    used_llm: bool
    provider: str
    model: str
    ssl_bypassed: bool
    grounded_tick: int
    sim_timestamp_utc: str


class ExecutiveBriefResponse(BaseModel):
    brief_markdown: str
    used_llm: bool
    provider: str
    model: str
    ssl_bypassed: bool
    generated_at: datetime


class QuarantineAIReviewResponse(BaseModel):
    node_id: str
    summary: str
    verification_checklist: list[str]
    used_llm: bool
    provider: str
    model: str
    ssl_bypassed: bool


# ---------------------------------------------------------------------------
# Phase 2/3: Unified HITL State Machine & On-Demand Agent LLM Synthesis
# ---------------------------------------------------------------------------
HITLStatusType = Literal["PENDING", "APPROVED", "REJECTED", "EXECUTED"]
HITLDecisionType = Literal["APPROVED", "REJECTED"]


class HITLActionSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action_id: str
    tick_id: int
    agent_name: str
    entity_type: str
    entity_id: str
    cluster_id: str
    action_type: str
    severity: str
    status: HITLStatusType
    proposed_payload_json: dict[str, Any] = Field(default_factory=dict)
    estimated_revenue_protected_usd: float = 0.0
    gpu_hours_saved: float = 0.0
    goodput_preserved_pct: float = 0.0
    rationale_summary: str = ""
    llm_diagnosis_json: dict[str, Any] = Field(default_factory=dict)
    requested_at: datetime
    decided_by: str = ""
    decided_at: Optional[datetime] = None
    decision_notes: str = ""
    executed_at: Optional[datetime] = None
    execution_result: str = ""


class HITLDecisionRequest(BaseModel):
    decision: HITLDecisionType
    execute_immediately: bool = True
    notes: str = Field(default="", max_length=500)


class HITLQueueOverviewResponse(BaseModel):
    pending_count: int
    approved_count: int
    executed_count: int
    rejected_count: int
    total_revenue_protected_usd: float
    total_gpu_hours_saved: float
    actions: list[HITLActionSchema]


class NodeDiagnosticResponse(BaseModel):
    node_id: str
    node_failure_risk_score: float
    estimated_revenue_at_risk_usd: float
    gpu_hours_at_risk: float
    plain_diagnosis: str
    if_ignored_impact: str
    recommended_hitl_action: str
    used_llm: bool
    provider: str
    model: str


class CoolingSynthesisResponse(BaseModel):
    rack_id: str
    throttling_risk_score: float
    projected_power_savings_kw: float
    goodput_preserved_pct: float
    estimated_revenue_protected_usd: float
    thermal_trend_summary: str
    operational_tradeoff: str
    proposed_setpoint: dict[str, Any]
    used_llm: bool
    provider: str
    model: str


class DiagnosticCheckItem(BaseModel):
    check_name: str
    status: Literal["PASS", "WARN", "FAIL"]
    detail: str


class IncidentBriefResponse(BaseModel):
    incident_id: str
    blast_radius_scope: str
    revenue_burn_usd_per_min: float
    estimated_revenue_at_risk_usd: float
    gpu_hours_saved: float
    diagnostic_checks: list[DiagnosticCheckItem] = Field(default_factory=list)
    root_cause_hypothesis: str
    blast_radius_summary: str
    remediation_runbook: list[str] = Field(default_factory=list)
    executive_summary: str
    used_llm: bool
    provider: str
    model: str


class MLFeedbackSampleSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    feedback_id: str
    captured_at: str
    timestamp_utc: str
    cluster_id: str
    node_id: str
    gpu_id: str
    gpu_model: str
    xid_error_code: int
    source_event_type: str
    source_ref_id: str
    resolution_strategy: str
    operator_verdict: str
    verified_y_realtime: int
    verified_y_72h: int
    prior_verified_fault_fixes: int
    prior_false_positive_clears: int
    sample_weight: float
    consumed_in_version: str
    notes: str


class MLModelVersionSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    version_tag: str
    trigger_reason: str
    training_rows_count: int
    feedback_rows_count: int
    realtime_f1: float
    realtime_roc_auc: float
    future_72h_f1: float
    future_72h_roc_auc: float
    promotion_status: str
    is_active: bool
    notes: str
    created_at: datetime


class MLSelfLearningStatusResponse(BaseModel):
    active_version: str
    unconsumed_feedback_count: int
    retrain_threshold: int
    total_feedback_samples: int
    confirmed_fault_samples: int
    false_positive_samples: int
    auto_retrain_enabled: bool = True
    versions: list[MLModelVersionSchema] = Field(default_factory=list)
    recent_feedback: list[MLFeedbackSampleSchema] = Field(default_factory=list)


LifecycleStageType = Literal[
    "ALERT_RAISED",
    "REMEDIATING",
    "BENCHMARK_TESTING",
    "RESOLVED",
    "MANUAL_INTERVENTION_NEEDED",
]


class LifecycleBenchmarkResult(BaseModel):
    test_id: str
    test_name: str
    tool_command: str
    target_benchmark: str
    measured_value: str
    status: Literal["PENDING", "RUNNING", "PASS", "FAIL"] = "PENDING"
    passed: Optional[bool] = None
    detail: str = ""


class LifecycleStageEvent(BaseModel):
    stage: LifecycleStageType
    timestamp_utc: str
    title: str
    detail: str
    narrative: str = ""


class EntityLifecycleSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    lifecycle_id: str
    entity_id: str
    entity_type: str
    cluster_id: str
    rack_id: str
    gpu_model: str
    scenario_kind: str
    stage: LifecycleStageType
    lock_active: bool
    just_restored: bool
    alert_type: str
    alert_metric: str
    alert_observed: str
    alert_threshold: str
    active_gpu_count: int
    revenue_at_risk_usd_per_min: float
    estimated_revenue_protected_usd: float
    gpu_hours_saved: float
    remediation_action: str
    benchmarks_passed_count: int
    benchmarks_total_count: int
    benchmark_results_json: list[LifecycleBenchmarkResult] = Field(default_factory=list)
    stage_narratives_json: dict[str, str] = Field(default_factory=dict)
    stage_timeline_json: list[LifecycleStageEvent] = Field(default_factory=list)
    final_outcome_brief: str = ""
    next_human_step: str = ""
    escalation_ticket_id: str = ""
    hitl_action_id: str = ""
    human_decision: str = ""
    used_llm: bool = False
    provider: str = "deterministic"
    model: str = "deterministic"
    started_at: datetime
    updated_at: datetime


class LifecycleTriggerRequest(BaseModel):
    entity_id: str = Field(default="cw-node-014", max_length=64)
    scenario: Literal["auto_recovery", "persistent_fault", "custom"] = "auto_recovery"
    step_delay_sec: float = Field(default=3.0, ge=0.0, le=10.0)
    custom_metrics: Optional[dict[str, Any]] = None


class LifecycleHumanDecisionRequest(BaseModel):
    action: Literal["APPROVE_RMA", "OVERRIDE_CLEAR", "ACKNOWLEDGE"]
    notes: str = Field(default="", max_length=500)
