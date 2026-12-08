"""SQLAlchemy ORM models for Agent 4 (Alert Triage) and Agent 5 (Usage Billing Validation).

Reuses the primary Base and single SQLite database (`coreweave_ops.db`).
All monetary and financial quantities use fixed-point Numeric(14, 2) / Numeric(12, 4)
columns rather than floating-point types.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ===========================================================================
# AGENT 4 TABLES: Alert Triage, Correlation, Incidents, Tickets, Runbooks
# ===========================================================================


class RunbookModel(Base):
    __tablename__ = "runbooks"

    runbook_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    fault_category: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    alert_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    diagnostic_steps: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    escalation_team: Mapped[str] = mapped_column(String(120), nullable=False)
    escalation_condition: Mapped[str] = mapped_column(Text, nullable=False)
    requires_human_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ResourceOwnershipModel(Base):
    __tablename__ = "resource_ownership"

    owner_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    team_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    region: Mapped[str] = mapped_column(String(64), nullable=False)
    responsibility_type: Mapped[str] = mapped_column(String(64), nullable=False)
    escalation_contact: Mapped[str] = mapped_column(String(200), nullable=False)
    shift_information: Mapped[str] = mapped_column(String(120), nullable=False)


class MaintenanceWindowModel(Base):
    __tablename__ = "maintenance_windows"

    maintenance_window_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    start_time: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    end_time: Mapped[str] = mapped_column(String(32), nullable=False)
    maintenance_type: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_status: Mapped[str] = mapped_column(String(32), nullable=False)
    affected_job_ids: Mapped[str] = mapped_column(Text, default="", nullable=False)
    maintenance_owner: Mapped[str] = mapped_column(String(160), nullable=False)


class IncidentModel(Base):
    __tablename__ = "incidents"

    incident_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    root_cause_category: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    root_cause_description: Mapped[str] = mapped_column(Text, nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, default=0.85, nullable=False)
    first_detected_at: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    resolved_at: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    incident_severity: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    affected_gpu_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    affected_node_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    affected_job_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    customer_impact: Mapped[str] = mapped_column(String(120), nullable=False)
    downtime_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    resolution_action: Mapped[str] = mapped_column(Text, nullable=False)
    assigned_team: Mapped[str] = mapped_column(String(120), nullable=False)
    assigned_owner: Mapped[str] = mapped_column(String(120), nullable=False)
    runbook_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    recurrence_flag: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_human_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    suppressed_duplicate_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    correlated_alert_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    plain_explanation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    resolution_mode: Mapped[str] = mapped_column(String(32), default="MANUAL_RBAC", index=True, nullable=False)
    resolution_strategy: Mapped[str] = mapped_column(String(64), default="GPU_DRAIN_RESET_OR_RMA", nullable=False)
    assigned_rbac_role: Mapped[str] = mapped_column(String(32), default="compute_sre", index=True, nullable=False)
    auto_resolved_at: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class AlertEventModel(Base):
    __tablename__ = "alert_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_alert_event_idempotency"),
        Index("ix_alert_cluster_ts", "cluster_id", "timestamp"),
    )

    alert_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    fingerprint: Mapped[str] = mapped_column(String(160), index=True, nullable=False)
    timestamp: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    gpu_id: Mapped[str] = mapped_column(String(64), nullable=False)
    cdu_id: Mapped[str] = mapped_column(String(32), nullable=False)
    source_agent: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    source_system: Mapped[str] = mapped_column(String(64), nullable=False)
    alert_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    alert_category: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_value: Mapped[float] = mapped_column(Float, nullable=False)
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    alert_message: Mapped[str] = mapped_column(Text, nullable=False)
    active_job_id: Mapped[str] = mapped_column(String(64), nullable=False)
    job_throttled_flag: Mapped[str] = mapped_column(String(8), default="NO", nullable=False)
    event_status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    correlation_group_id: Mapped[str] = mapped_column(String(32), index=True, default="", nullable=False)
    incident_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("incidents.incident_id"), nullable=True, index=True
    )


class AlertCorrelationModel(Base):
    __tablename__ = "alert_correlations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    correlation_group_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    incident_id: Mapped[str] = mapped_column(String(32), ForeignKey("incidents.incident_id"), index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), nullable=False)
    cdu_id: Mapped[str] = mapped_column(String(32), nullable=False)
    correlation_rule: Mapped[str] = mapped_column(String(120), nullable=False)
    alert_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    suppressed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    evidence_summary: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class IncidentEvidenceModel(Base):
    __tablename__ = "incident_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(32), ForeignKey("incidents.incident_id"), index=True, nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_agent: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(64), nullable=False)
    detail_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RepairTicketModel(Base):
    __tablename__ = "repair_tickets"

    ticket_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    incident_id: Mapped[str] = mapped_column(String(32), ForeignKey("incidents.incident_id"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    affected_resources: Mapped[str] = mapped_column(String(255), nullable=False)
    root_cause: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    assigned_team: Mapped[str] = mapped_column(String(120), nullable=False)
    assigned_owner: Mapped[str] = mapped_column(String(120), nullable=False)
    runbook_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    sla_target_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    ticket_created_at: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    ticket_status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    acknowledgement_time: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    acknowledged_by: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    resolution_time: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    resolution_action: Mapped[str] = mapped_column(Text, default="", nullable=False)
    escalation_flag: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sla_breach_flag: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    external_itsm_system: Mapped[str] = mapped_column(String(64), default="INTERNAL_ONLY_SERVICENOW_READY", nullable=False)
    external_ticket_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    resolution_mode: Mapped[str] = mapped_column(String(32), default="MANUAL_RBAC", index=True, nullable=False)
    resolution_strategy: Mapped[str] = mapped_column(String(64), default="GPU_DRAIN_RESET_OR_RMA", index=True, nullable=False)
    assigned_rbac_role: Mapped[str] = mapped_column(String(32), default="compute_sre", index=True, nullable=False)
    completed_by: Mapped[str] = mapped_column(String(120), default="", nullable=False)


class TicketHistoryModel(Base):
    __tablename__ = "ticket_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[str] = mapped_column(String(32), ForeignKey("repair_tickets.ticket_id"), index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    previous_status: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# ===========================================================================
# AGENT 5 TABLES: Usage Billing Validation & Financial Governance (Numeric Decimal)
# ===========================================================================


class CustomerModel(Base):
    __tablename__ = "customers"

    customer_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    customer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    customer_segment: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    region: Mapped[str] = mapped_column(String(64), nullable=False)
    billing_currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    billing_status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False)


class CustomerContractModel(Base):
    __tablename__ = "customer_contracts"

    contract_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(32), ForeignKey("customers.customer_id"), index=True, nullable=False)
    contract_start_date: Mapped[str] = mapped_column(String(16), nullable=False)
    contract_end_date: Mapped[str] = mapped_column(String(16), nullable=False)
    contract_status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    committed_gpu_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gpu_model: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    billing_model: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    contracted_hourly_rate: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    minimum_commitment: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    overage_rate: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    reserved_capacity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(32), nullable=False)
    sla_tier: Mapped[str] = mapped_column(String(32), nullable=False)
    payment_terms: Mapped[str] = mapped_column(String(32), nullable=False)


class ContractRateCardModel(Base):
    __tablename__ = "contract_rate_cards"

    rate_card_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    contract_id: Mapped[str] = mapped_column(String(32), ForeignKey("customer_contracts.contract_id"), index=True, nullable=False)
    customer_id: Mapped[str] = mapped_column(String(32), ForeignKey("customers.customer_id"), index=True, nullable=False)
    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False)
    billing_model: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_start_date: Mapped[str] = mapped_column(String(16), nullable=False)
    effective_end_date: Mapped[str] = mapped_column(String(16), nullable=False)
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    reserved_capacity_rate: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    on_demand_rate: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    overage_rate: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    minimum_billable_hours: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    rounding_policy: Mapped[str] = mapped_column(String(32), nullable=False)


class GPUUsageRecordModel(Base):
    __tablename__ = "gpu_usage_records"
    __table_args__ = (Index("ix_usage_contract_period", "contract_id", "billing_period"),)

    usage_record_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(32), ForeignKey("customers.customer_id"), index=True, nullable=False)
    contract_id: Mapped[str] = mapped_column(String(32), ForeignKey("customer_contracts.contract_id"), index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    gpu_id: Mapped[str] = mapped_column(String(64), nullable=False)
    active_job_id: Mapped[str] = mapped_column(String(64), nullable=False)
    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False)
    usage_start_time: Mapped[str] = mapped_column(String(32), nullable=False)
    usage_end_time: Mapped[str] = mapped_column(String(32), nullable=False)
    allocated_gpu_hours: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    actual_gpu_hours: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    billable_gpu_hours: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    utilization_percentage: Mapped[float] = mapped_column(Float, nullable=False)
    usage_status: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    metering_source: Mapped[str] = mapped_column(String(64), nullable=False)
    metering_timestamp: Mapped[str] = mapped_column(String(32), nullable=False)
    billing_period: Mapped[str] = mapped_column(String(24), index=True, nullable=False)


class DraftInvoiceModel(Base):
    __tablename__ = "draft_invoices"

    invoice_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(32), ForeignKey("customers.customer_id"), index=True, nullable=False)
    contract_id: Mapped[str] = mapped_column(String(32), ForeignKey("customer_contracts.contract_id"), index=True, nullable=False)
    billing_period_start: Mapped[str] = mapped_column(String(16), nullable=False)
    billing_period_end: Mapped[str] = mapped_column(String(16), nullable=False)
    invoice_date: Mapped[str] = mapped_column(String(16), nullable=False)
    due_date: Mapped[str] = mapped_column(String(16), nullable=False)
    invoice_status: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    total_gpu_usage_charges: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_reserved_capacity_charges: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_overage_charges: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_sla_credits: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_prepaid_adjustments: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    invoice_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)


class InvoiceLineItemModel(Base):
    __tablename__ = "invoice_line_items"

    invoice_line_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String(32), ForeignKey("draft_invoices.invoice_id"), index=True, nullable=False)
    customer_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    contract_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    gpu_model: Mapped[str] = mapped_column(String(64), nullable=False)
    charge_type: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    usage_record_reference: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    unit_rate: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    line_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    billing_period: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)


class PrepaymentTransactionModel(Base):
    __tablename__ = "prepayment_transactions"

    transaction_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(32), ForeignKey("customers.customer_id"), index=True, nullable=False)
    contract_id: Mapped[str] = mapped_column(String(32), ForeignKey("customer_contracts.contract_id"), index=True, nullable=False)
    transaction_date: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    transaction_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    opening_balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    closing_balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    applied_invoice_id: Mapped[str] = mapped_column(String(32), default="", nullable=False, index=True)
    transaction_reference: Mapped[str] = mapped_column(String(120), nullable=False)
    transaction_status: Mapped[str] = mapped_column(String(32), nullable=False)


class SLACreditRecordModel(Base):
    __tablename__ = "sla_credit_records"

    sla_credit_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(32), ForeignKey("customers.customer_id"), index=True, nullable=False)
    contract_id: Mapped[str] = mapped_column(String(32), ForeignKey("customer_contracts.contract_id"), index=True, nullable=False)
    incident_id: Mapped[str] = mapped_column(String(32), ForeignKey("incidents.incident_id"), index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), nullable=False)
    affected_job_id: Mapped[str] = mapped_column(String(64), nullable=False)
    incident_start_time: Mapped[str] = mapped_column(String(32), nullable=False)
    incident_end_time: Mapped[str] = mapped_column(String(32), nullable=False)
    service_downtime_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    sla_threshold: Mapped[str] = mapped_column(String(16), nullable=False)
    credit_percentage: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    eligible_credit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    approved_credit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    credit_status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    linked_invoice_id: Mapped[str] = mapped_column(String(32), ForeignKey("draft_invoices.invoice_id"), index=True, nullable=False)


class BillingExceptionModel(Base):
    __tablename__ = "billing_exceptions"

    exception_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String(32), ForeignKey("draft_invoices.invoice_id"), index=True, nullable=False)
    customer_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    contract_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    billing_period: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    exception_code: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    financial_impact_class: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    draft_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    discrepancy_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    discrepancy_percentage: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), index=True, default="PENDING_FINANCE_REVIEW", nullable=False)
    technical_reason: Mapped[str] = mapped_column(Text, nullable=False)
    simple_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_correction: Mapped[str] = mapped_column(Text, nullable=False)
    provenance_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    audit_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class BillingReconciliationRunModel(Base):
    __tablename__ = "billing_reconciliation_runs"

    run_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    tick_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    trigger_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    invoices_checked: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    validated_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    exception_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    review_required_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_revenue_leakage: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    total_customer_overbilling: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    accuracy_vs_ground_truth_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class BillingApprovalAuditModel(Base):
    __tablename__ = "billing_approval_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exception_id: Mapped[str] = mapped_column(String(32), ForeignKey("billing_exceptions.exception_id"), index=True, nullable=False)
    invoice_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    user_email: Mapped[str] = mapped_column(String(255), nullable=False)
    user_role: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False)  # APPROVED | REJECTED
    original_exception_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    comments: Mapped[str] = mapped_column(Text, default="", nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class TriageAuditLogModel(Base):
    __tablename__ = "triage_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    audit_id: Mapped[str] = mapped_column(String(48), unique=True, index=True, nullable=False)
    cluster_id: Mapped[str] = mapped_column(String(64), default="", index=True, nullable=False)
    rack_id: Mapped[str] = mapped_column(String(64), default="", index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), default="", index=True, nullable=False)
    alert_id: Mapped[str] = mapped_column(String(64), default="", index=True, nullable=False)
    incident_id: Mapped[str] = mapped_column(String(64), default="", index=True, nullable=False)
    ticket_id: Mapped[str] = mapped_column(String(64), default="", index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(160), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    previous_state: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    new_state: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    resolution_mode: Mapped[str] = mapped_column(String(32), default="", index=True, nullable=False)
    resolution_strategy: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    assigned_rbac_role: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    timestamp_utc: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
