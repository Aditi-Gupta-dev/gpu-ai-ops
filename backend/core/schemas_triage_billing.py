"""Pydantic v2 request and response schemas for Agent 4 (Alert Triage) and Agent 5 (Usage Billing Validation)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def _decimal_to_str(v: Any) -> str:
    if isinstance(v, Decimal):
        return f"{v}"
    return str(v)


DecimalStr = Annotated[str, BeforeValidator(_decimal_to_str)]


IncidentSeverityType = Literal["P1", "P2", "P3", "P4"]
ValidationStatusType = Literal["VALIDATED", "EXCEPTION", "REVIEW_REQUIRED"]
ApprovalDecisionType = Literal["APPROVED", "REJECTED"]


# ===========================================================================
# AGENT 4 SCHEMAS: Alert Triage Agent
# ===========================================================================


class NormalizedAlertSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    alert_id: str
    event_id: str
    fingerprint: str
    timestamp: str
    cluster_id: str
    rack_id: str
    node_id: str
    gpu_id: str
    cdu_id: str
    source_agent: str
    source_system: str
    alert_type: str
    alert_category: str
    metric_name: str
    observed_value: float
    threshold_value: float
    severity: IncidentSeverityType
    alert_message: str
    active_job_id: str
    job_throttled_flag: str
    event_status: str
    correlation_group_id: str
    incident_id: Optional[str] = None


class RunbookSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    runbook_id: str
    fault_category: str
    alert_type: str
    severity: str
    diagnostic_steps: str
    recommended_action: str
    escalation_team: str
    escalation_condition: str
    requires_human_approval: bool


class ResourceOwnershipSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    owner_id: str
    team_name: str
    cluster_id: str
    rack_id: str
    node_id: str
    region: str
    responsibility_type: str
    escalation_contact: str
    shift_information: str


class RepairTicketSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticket_id: str
    incident_id: str
    title: str
    description: str
    severity: IncidentSeverityType
    affected_resources: str
    root_cause: str
    evidence: str
    recommended_action: str
    assigned_team: str
    assigned_owner: str
    runbook_id: str
    sla_target_minutes: int
    ticket_created_at: str
    ticket_status: str
    acknowledgement_time: str
    acknowledged_by: str
    resolution_time: str
    resolution_action: str
    escalation_flag: bool
    sla_breach_flag: bool
    external_itsm_system: str
    external_ticket_confirmed: bool
    resolution_mode: str = "MANUAL_RBAC"
    resolution_strategy: str = "GPU_DRAIN_RESET_OR_RMA"
    assigned_rbac_role: str = "compute_sre"
    completed_by: str = ""


class IncidentSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    incident_id: str
    cluster_id: str
    rack_id: str
    node_id: str
    root_cause_category: str
    root_cause_description: str
    confidence_score: float
    first_detected_at: str
    resolved_at: str
    incident_severity: IncidentSeverityType
    affected_gpu_count: int
    affected_node_count: int
    affected_job_count: int
    customer_impact: str
    downtime_minutes: int
    resolution_status: str
    resolution_action: str
    assigned_team: str
    assigned_owner: str
    runbook_id: str
    recurrence_flag: bool
    requires_human_approval: bool
    suppressed_duplicate_count: int
    correlated_alert_count: int
    plain_explanation: str
    # Phase 2/3 Revenue & Blast-Radius Enrichment
    blast_radius_scope: str = "NODE"
    revenue_burn_usd_per_min: float = 0.0
    estimated_revenue_at_risk_usd: float = 0.0
    gpu_hours_saved: float = 0.0
    hitl_lock_state: str = "NONE"
    pending_hitl_action_id: Optional[str] = None
    resolution_mode: str = "MANUAL_RBAC"
    resolution_strategy: str = "GPU_DRAIN_RESET_OR_RMA"
    assigned_rbac_role: str = "compute_sre"
    auto_resolved_at: str = ""


class AlertCorrelationSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    correlation_group_id: str
    incident_id: str
    cluster_id: str
    rack_id: str
    cdu_id: str
    correlation_rule: str
    alert_count: int
    suppressed_count: int
    evidence_summary: str


class IncidentDetailResponse(BaseModel):
    incident: IncidentSchema
    alerts: list[NormalizedAlertSchema]
    tickets: list[RepairTicketSchema]
    runbook: Optional[RunbookSchema] = None
    ownership: list[ResourceOwnershipSchema] = Field(default_factory=list)
    correlation: Optional[AlertCorrelationSchema] = None
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class TicketAcknowledgeRequest(BaseModel):
    notes: str = Field(default="Acknowledged by SRE operator", max_length=500)


class TicketEscalateRequest(BaseModel):
    reason: str = Field(default="Escalated to Cluster Admin / Shift Lead", max_length=500)
    target_role: str = Field(default="admin", max_length=32)


class TicketCompleteRequest(BaseModel):
    resolution_action: str = Field(min_length=3, max_length=500)
    operator_verdict: str = Field(default="CONFIRMED_FAULT", max_length=48)
    notes: str = Field(default="", max_length=500)


class TriageAuditLogSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    audit_id: str
    cluster_id: str
    rack_id: str
    node_id: str
    alert_id: str
    incident_id: str
    ticket_id: str
    event_type: str
    actor_type: str
    actor_id: str
    actor_role: str
    previous_state: str
    new_state: str
    resolution_mode: str
    resolution_strategy: str
    assigned_rbac_role: str
    summary: str
    details_json: str
    timestamp_utc: str
    created_at: datetime


class IncidentResolveRequest(BaseModel):
    resolution_action: str = Field(min_length=4, max_length=500)
    human_approved: bool = Field(default=True)
    notes: str = Field(default="", max_length=500)


class AlertTriageKPIs(BaseModel):
    total_alerts: int
    active_incidents: int
    critical_incidents: int
    duplicate_alerts_suppressed: int
    alerts_grouped_into_incidents: int
    unacknowledged_incidents: int
    mean_time_to_acknowledge_min: float
    mean_time_to_resolve_min: float
    noise_reduction_pct: float
    escalated_tickets: int
    recurring_incidents: int
    live_revenue_burn_usd_per_min: float = 0.0
    total_revenue_at_risk_usd: float = 0.0
    total_gpu_hours_saved: float = 0.0
    pending_hitl_count: int = 0
    ai_auto_resolved_tickets: int = 0
    manual_rbac_tickets: int = 0
    ai_auto_resolution_rate_pct: float = 0.0
    compute_sre_open_tickets: int = 0
    facilities_ops_open_tickets: int = 0
    auto_resolution_breakdown: dict[str, int] = Field(default_factory=dict)


class AlertTriageOverviewResponse(BaseModel):
    tick_id: int
    sim_timestamp_utc: str
    kpis: AlertTriageKPIs
    recent_alerts: list[NormalizedAlertSchema]
    active_incidents: list[IncidentSchema]
    open_tickets: list[RepairTicketSchema]
    correlations: list[AlertCorrelationSchema]
    runbooks: list[RunbookSchema]
    ownership: list[ResourceOwnershipSchema]


# ===========================================================================
# AGENT 5 SCHEMAS: Usage Billing Validation Agent
# ===========================================================================


class CustomerSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    customer_id: str
    customer_name: str
    customer_segment: str
    region: str
    billing_currency: str
    billing_status: str


class CustomerContractSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    contract_id: str
    customer_id: str
    contract_start_date: str
    contract_end_date: str
    contract_status: str
    committed_gpu_count: int
    gpu_model: str
    cluster_id: str
    billing_model: str
    contracted_hourly_rate: DecimalStr
    minimum_commitment: DecimalStr
    overage_rate: DecimalStr
    reserved_capacity: int
    billing_cycle: str
    sla_tier: str
    payment_terms: str


class GPUUsageRecordSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    usage_record_id: str
    customer_id: str
    contract_id: str
    cluster_id: str
    rack_id: str
    node_id: str
    gpu_id: str
    active_job_id: str
    gpu_model: str
    usage_start_time: str
    usage_end_time: str
    allocated_gpu_hours: DecimalStr
    actual_gpu_hours: DecimalStr
    billable_gpu_hours: DecimalStr
    utilization_percentage: float
    usage_status: str
    metering_source: str
    metering_timestamp: str
    billing_period: str


class DraftInvoiceSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    invoice_id: str
    customer_id: str
    contract_id: str
    billing_period_start: str
    billing_period_end: str
    invoice_date: str
    due_date: str
    invoice_status: str
    total_gpu_usage_charges: DecimalStr
    total_reserved_capacity_charges: DecimalStr
    total_overage_charges: DecimalStr
    total_sla_credits: DecimalStr
    total_prepaid_adjustments: DecimalStr
    tax_amount: DecimalStr
    invoice_total: DecimalStr
    currency: str


class InvoiceLineItemSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    invoice_line_id: str
    invoice_id: str
    customer_id: str
    contract_id: str
    gpu_model: str
    charge_type: str
    usage_record_reference: str
    quantity: DecimalStr
    unit: str
    unit_rate: DecimalStr
    line_amount: DecimalStr
    billing_period: str
    description: str


class PrepaymentTransactionSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transaction_id: str
    customer_id: str
    contract_id: str
    transaction_date: str
    transaction_type: str
    transaction_amount: DecimalStr
    currency: str
    opening_balance: DecimalStr
    closing_balance: DecimalStr
    applied_invoice_id: str
    transaction_reference: str
    transaction_status: str


class SLACreditRecordSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sla_credit_id: str
    customer_id: str
    contract_id: str
    incident_id: str
    cluster_id: str
    affected_job_id: str
    incident_start_time: str
    incident_end_time: str
    service_downtime_minutes: int
    sla_threshold: str
    credit_percentage: DecimalStr
    eligible_credit_amount: DecimalStr
    approved_credit_amount: DecimalStr
    credit_status: str
    linked_invoice_id: str


class BillingExceptionSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exception_id: str
    invoice_id: str
    customer_id: str
    contract_id: str
    billing_period: str
    exception_code: str
    financial_impact_class: str
    expected_amount: DecimalStr
    draft_amount: DecimalStr
    discrepancy_amount: DecimalStr
    discrepancy_percentage: DecimalStr
    currency: str
    validation_status: str
    approval_status: str
    technical_reason: str
    simple_explanation: str
    recommended_correction: str
    provenance_json: dict[str, Any]
    audit_reference: str


class BillingApprovalDecisionRequest(BaseModel):
    comments: str = Field(default="Reviewed against contract rate card and usage ledger.", min_length=3, max_length=600)


class BillingApprovalAuditSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    exception_id: str
    invoice_id: str
    user_id: int
    user_email: str
    user_role: str
    decision: ApprovalDecisionType
    original_exception_json: dict[str, Any]
    comments: str
    decided_at: datetime


class InvoiceValidationLineComparison(BaseModel):
    charge_type: str
    draft_amount: str
    expected_amount: str
    difference: str
    note: str


class InvoiceValidationResultSchema(BaseModel):
    invoice: DraftInvoiceSchema
    customer: CustomerSchema
    contract: CustomerContractSchema
    validation_status: ValidationStatusType
    expected_amount: str
    draft_amount: str
    discrepancy_amount: str
    discrepancy_percentage: str
    line_items: list[InvoiceLineItemSchema]
    line_comparisons: list[InvoiceValidationLineComparison]
    exceptions: list[BillingExceptionSchema]
    calculation_breakdown: dict[str, Any]
    recommended_correction: str
    requires_finance_approval: bool
    audit_reference: str
    sla_credits: list[SLACreditRecordSchema] = Field(default_factory=list)
    prepayments: list[PrepaymentTransactionSchema] = Field(default_factory=list)


class BillingReconciliationRunSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: str
    tick_id: int
    trigger_reason: str
    invoices_checked: int
    validated_count: int
    exception_count: int
    review_required_count: int
    total_revenue_leakage: DecimalStr
    total_customer_overbilling: DecimalStr
    accuracy_vs_ground_truth_pct: float
    created_at: datetime


class UsageBillingKPIs(BaseModel):
    total_customers: int
    active_contracts: int
    invoices_validated: int
    invoices_with_exceptions: int
    potential_revenue_leakage: str
    potential_customer_overbilling: str
    total_prepayment_balances: str
    missing_sla_credits_amount: str
    billing_reconciliation_accuracy_pct: float


class UsageBillingOverviewResponse(BaseModel):
    tick_id: int
    sim_timestamp_utc: str
    kpis: UsageBillingKPIs
    recent_invoices: list[DraftInvoiceSchema]
    exceptions: list[BillingExceptionSchema]
    reconciliation_runs: list[BillingReconciliationRunSchema]
    approval_audit: list[BillingApprovalAuditSchema]


class TriageIncidentRemediateRequest(BaseModel):
    step_delay_sec: float = Field(default=2.0, ge=0.0, le=10.0)


class TriageNodeDrillRequest(BaseModel):
    cluster_id: Optional[str] = Field(default=None, max_length=64)
    node_id: str = Field(min_length=3, max_length=64)
    scenario: Literal["auto_recovery", "persistent_fault"] = "auto_recovery"
    step_delay_sec: float = Field(default=2.0, ge=0.0, le=10.0)


class TriageNodeTargetItem(BaseModel):
    node_id: str
    cluster_id: str
    rack_id: str
    gpu_model: str
    gpu_count: int
    live_severity: str = "OK"
    lifecycle_stage: Optional[str] = None
    open_incident_count: int = 0


class TriageTopologyTargetsResponse(BaseModel):
    clusters: list[str]
    nodes: list[TriageNodeTargetItem]
