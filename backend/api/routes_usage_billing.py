"""Protected REST API routes for Agent 5: Usage Billing Validation Agent."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.agents.usage_billing import (
    compute_usage_billing_kpis,
    reconcile_prepayment_ledger,
    validate_single_invoice,
)
from backend.core.auth import get_current_user, require_roles
from backend.core.database import UserModel, get_db
from backend.core.models_triage_billing import (
    BillingApprovalAuditModel,
    BillingExceptionModel,
    BillingReconciliationRunModel,
    CustomerContractModel,
    CustomerModel,
    DraftInvoiceModel,
    GPUUsageRecordModel,
    PrepaymentTransactionModel,
    SLACreditRecordModel,
)
from backend.core.schemas_triage_billing import (
    BillingApprovalAuditSchema,
    BillingApprovalDecisionRequest,
    BillingExceptionSchema,
    BillingReconciliationRunSchema,
    CustomerContractSchema,
    CustomerSchema,
    DraftInvoiceSchema,
    GPUUsageRecordSchema,
    InvoiceValidationResultSchema,
    PrepaymentTransactionSchema,
    SLACreditRecordSchema,
    UsageBillingOverviewResponse,
)
from backend.orchestrator.engine import get_ops_engine

router = APIRouter(prefix="/api/usage-billing", tags=["Agent 5: Usage Billing Validation"])


@router.get("/overview", response_model=UsageBillingOverviewResponse)
def get_usage_billing_overview(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UsageBillingOverviewResponse:
    engine = get_ops_engine()
    kpis = compute_usage_billing_kpis(db)
    recent_invoices = (
        db.query(DraftInvoiceModel)
        .order_by(desc(DraftInvoiceModel.invoice_date), DraftInvoiceModel.invoice_id)
        .limit(40)
        .all()
    )
    exceptions = (
        db.query(BillingExceptionModel)
        .order_by(BillingExceptionModel.approval_status.asc(), desc(BillingExceptionModel.created_at))
        .limit(60)
        .all()
    )
    recon_runs = (
        db.query(BillingReconciliationRunModel)
        .order_by(desc(BillingReconciliationRunModel.created_at))
        .limit(20)
        .all()
    )
    audits = (
        db.query(BillingApprovalAuditModel)
        .order_by(desc(BillingApprovalAuditModel.decided_at))
        .limit(30)
        .all()
    )
    return UsageBillingOverviewResponse(
        tick_id=engine.current_tick,
        sim_timestamp_utc=engine.sim_timestamp_utc,
        kpis=kpis,
        recent_invoices=[DraftInvoiceSchema.model_validate(i) for i in recent_invoices],
        exceptions=[BillingExceptionSchema.model_validate(e) for e in exceptions],
        reconciliation_runs=[BillingReconciliationRunSchema.model_validate(r) for r in recon_runs],
        approval_audit=[BillingApprovalAuditSchema.model_validate(a) for a in audits],
    )


@router.get("/customers", response_model=list[CustomerSchema])
def list_customers(
    segment: Optional[str] = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CustomerSchema]:
    q = db.query(CustomerModel)
    if segment:
        q = q.filter(CustomerModel.customer_segment == segment)
    rows = q.order_by(CustomerModel.customer_id).limit(limit).all()
    return [CustomerSchema.model_validate(r) for r in rows]


@router.get("/contracts", response_model=list[CustomerContractSchema])
def list_contracts(
    customer_id: Optional[str] = Query(default=None),
    cluster_id: Optional[str] = Query(default=None),
    gpu_model: Optional[str] = Query(default=None),
    billing_model: Optional[str] = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CustomerContractSchema]:
    q = db.query(CustomerContractModel)
    if customer_id:
        q = q.filter(CustomerContractModel.customer_id == customer_id)
    if cluster_id:
        q = q.filter(CustomerContractModel.cluster_id == cluster_id)
    if gpu_model:
        q = q.filter(CustomerContractModel.gpu_model == gpu_model)
    if billing_model:
        q = q.filter(CustomerContractModel.billing_model == billing_model)
    rows = q.order_by(CustomerContractModel.contract_id).limit(limit).all()
    return [CustomerContractSchema.model_validate(r) for r in rows]


@router.get("/usage", response_model=list[GPUUsageRecordSchema])
def list_gpu_usage(
    customer_id: Optional[str] = Query(default=None),
    contract_id: Optional[str] = Query(default=None),
    cluster_id: Optional[str] = Query(default=None),
    gpu_model: Optional[str] = Query(default=None),
    billing_period: Optional[str] = Query(default=None),
    usage_status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GPUUsageRecordSchema]:
    q = db.query(GPUUsageRecordModel)
    if customer_id:
        q = q.filter(GPUUsageRecordModel.customer_id == customer_id)
    if contract_id:
        q = q.filter(GPUUsageRecordModel.contract_id == contract_id)
    if cluster_id:
        q = q.filter(GPUUsageRecordModel.cluster_id == cluster_id)
    if gpu_model:
        q = q.filter(GPUUsageRecordModel.gpu_model == gpu_model)
    if billing_period:
        q = q.filter(GPUUsageRecordModel.billing_period == billing_period)
    if usage_status:
        q = q.filter(GPUUsageRecordModel.usage_status == usage_status)
    rows = q.order_by(desc(GPUUsageRecordModel.usage_start_time)).limit(limit).all()
    return [GPUUsageRecordSchema.model_validate(r) for r in rows]


@router.get("/invoices", response_model=list[DraftInvoiceSchema])
def list_invoices(
    customer_id: Optional[str] = Query(default=None),
    contract_id: Optional[str] = Query(default=None),
    invoice_status: Optional[str] = Query(default=None),
    billing_period_start: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DraftInvoiceSchema]:
    q = db.query(DraftInvoiceModel)
    if customer_id:
        q = q.filter(DraftInvoiceModel.customer_id == customer_id)
    if contract_id:
        q = q.filter(DraftInvoiceModel.contract_id == contract_id)
    if invoice_status:
        q = q.filter(DraftInvoiceModel.invoice_status == invoice_status)
    if billing_period_start:
        q = q.filter(DraftInvoiceModel.billing_period_start >= billing_period_start)
    rows = q.order_by(desc(DraftInvoiceModel.invoice_date), DraftInvoiceModel.invoice_id).limit(limit).all()
    return [DraftInvoiceSchema.model_validate(r) for r in rows]


@router.get("/invoices/{invoice_id}", response_model=InvoiceValidationResultSchema)
def get_invoice_detail(
    invoice_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvoiceValidationResultSchema:
    inv = db.get(DraftInvoiceModel, invoice_id)
    if inv is None:
        raise HTTPException(status_code=404, detail=f"Draft invoice '{invoice_id}' not found.")
    return validate_single_invoice(inv=inv, db=db, persist_exceptions=False)


@router.post("/invoices/{invoice_id}/validate", response_model=InvoiceValidationResultSchema)
def validate_invoice_endpoint(
    invoice_id: str,
    _: UserModel = Depends(require_roles("operator", "admin", "finance")),
    db: Session = Depends(get_db),
) -> InvoiceValidationResultSchema:
    inv = db.get(DraftInvoiceModel, invoice_id)
    if inv is None:
        raise HTTPException(status_code=404, detail=f"Draft invoice '{invoice_id}' not found.")
    res = validate_single_invoice(inv=inv, db=db, persist_exceptions=True)
    db.commit()
    return res


@router.get("/exceptions", response_model=list[BillingExceptionSchema])
def list_billing_exceptions(
    customer_id: Optional[str] = Query(default=None),
    contract_id: Optional[str] = Query(default=None),
    billing_period: Optional[str] = Query(default=None),
    exception_code: Optional[str] = Query(default=None),
    validation_status: Optional[str] = Query(default=None),
    approval_status: Optional[str] = Query(default=None),
    limit: int = Query(default=150, ge=1, le=600),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BillingExceptionSchema]:
    q = db.query(BillingExceptionModel)
    if customer_id:
        q = q.filter(BillingExceptionModel.customer_id == customer_id)
    if contract_id:
        q = q.filter(BillingExceptionModel.contract_id == contract_id)
    if billing_period:
        q = q.filter(BillingExceptionModel.billing_period == billing_period)
    if exception_code:
        q = q.filter(BillingExceptionModel.exception_code == exception_code)
    if validation_status:
        q = q.filter(BillingExceptionModel.validation_status == validation_status)
    if approval_status:
        q = q.filter(BillingExceptionModel.approval_status == approval_status)
    rows = q.order_by(desc(BillingExceptionModel.created_at), BillingExceptionModel.exception_id).limit(limit).all()
    return [BillingExceptionSchema.model_validate(r) for r in rows]


@router.get("/exceptions/{exception_id}", response_model=dict[str, Any])
def get_billing_exception_detail(
    exception_id: str,
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    exc = db.get(BillingExceptionModel, exception_id)
    if exc is None:
        raise HTTPException(status_code=404, detail=f"Billing exception '{exception_id}' not found.")
    audits = (
        db.query(BillingApprovalAuditModel)
        .filter(BillingApprovalAuditModel.exception_id == exception_id)
        .order_by(desc(BillingApprovalAuditModel.decided_at))
        .all()
    )
    return {
        "exception": BillingExceptionSchema.model_validate(exc),
        "approval_history": [BillingApprovalAuditSchema.model_validate(a) for a in audits],
    }


@router.get("/prepayments", response_model=dict[str, Any])
def list_prepayments(
    contract_id: Optional[str] = Query(default=None),
    customer_id: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = db.query(PrepaymentTransactionModel)
    if contract_id:
        q = q.filter(PrepaymentTransactionModel.contract_id == contract_id)
    if customer_id:
        q = q.filter(PrepaymentTransactionModel.customer_id == customer_id)
    rows = q.order_by(desc(PrepaymentTransactionModel.transaction_date)).limit(limit).all()
    reconciliation = reconcile_prepayment_ledger(db, contract_id=contract_id)
    return {
        "reconciliation": reconciliation,
        "transactions": [PrepaymentTransactionSchema.model_validate(r) for r in rows],
    }


@router.get("/sla-credits", response_model=list[SLACreditRecordSchema])
def list_sla_credits(
    customer_id: Optional[str] = Query(default=None),
    credit_status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SLACreditRecordSchema]:
    q = db.query(SLACreditRecordModel)
    if customer_id:
        q = q.filter(SLACreditRecordModel.customer_id == customer_id)
    if credit_status:
        q = q.filter(SLACreditRecordModel.credit_status == credit_status)
    rows = q.order_by(SLACreditRecordModel.sla_credit_id).limit(limit).all()
    return [SLACreditRecordSchema.model_validate(r) for r in rows]


@router.get("/reconciliation-history", response_model=list[BillingReconciliationRunSchema])
def list_reconciliation_history(
    limit: int = Query(default=30, ge=1, le=200),
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BillingReconciliationRunSchema]:
    rows = (
        db.query(BillingReconciliationRunModel)
        .order_by(desc(BillingReconciliationRunModel.created_at))
        .limit(limit)
        .all()
    )
    return [BillingReconciliationRunSchema.model_validate(r) for r in rows]


@router.get("/reports", response_model=dict[str, Any])
def get_billing_reports(
    _: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    kpis = compute_usage_billing_kpis(db)
    ex_rows = db.query(BillingExceptionModel).all()
    by_code: dict[str, int] = {}
    leakage_by_code: dict[str, Decimal] = {}
    overbill_by_code: dict[str, Decimal] = {}
    for e in ex_rows:
        by_code[e.exception_code] = by_code.get(e.exception_code, 0) + 1
        d = Decimal(str(e.discrepancy_amount))
        if d < Decimal("0.00"):
            leakage_by_code[e.exception_code] = leakage_by_code.get(e.exception_code, Decimal("0.00")) + abs(d)
        elif d > Decimal("0.00"):
            overbill_by_code[e.exception_code] = overbill_by_code.get(e.exception_code, Decimal("0.00")) + d

    audits = (
        db.query(BillingApprovalAuditModel)
        .order_by(desc(BillingApprovalAuditModel.decided_at))
        .limit(50)
        .all()
    )
    return {
        "kpis": kpis.model_dump(),
        "exceptions_by_code": by_code,
        "revenue_leakage_by_code": {k: f"{v:.2f}" for k, v in leakage_by_code.items()},
        "overbilling_by_code": {k: f"{v:.2f}" for k, v in overbill_by_code.items()},
        "prepayment_reconciliation": reconcile_prepayment_ledger(db),
        "approval_audit": [BillingApprovalAuditSchema.model_validate(a).model_dump() for a in audits],
    }


def _record_finance_decision(
    *,
    exception_id: str,
    decision: str,
    comments: str,
    user: UserModel,
    db: Session,
) -> BillingExceptionSchema:
    exc = db.get(BillingExceptionModel, exception_id)
    if exc is None:
        raise HTTPException(status_code=404, detail=f"Billing exception '{exception_id}' not found.")

    snapshot = BillingExceptionSchema.model_validate(exc).model_dump(mode="json")
    exc.approval_status = "APPROVED" if decision == "APPROVED" else "REJECTED"
    exc.updated_at = datetime.now(timezone.utc)

    db.add(
        BillingApprovalAuditModel(
            exception_id=exc.exception_id,
            invoice_id=exc.invoice_id,
            user_id=user.id,
            user_email=user.email,
            user_role=user.role,
            decision=decision,
            original_exception_json=snapshot,
            comments=comments,
        )
    )
    db.commit()
    db.refresh(exc)
    return BillingExceptionSchema.model_validate(exc)


@router.post("/exceptions/{exception_id}/approve", response_model=BillingExceptionSchema)
def approve_billing_exception(
    exception_id: str,
    payload: BillingApprovalDecisionRequest,
    user: UserModel = Depends(require_roles("finance", "admin")),
    db: Session = Depends(get_db),
) -> BillingExceptionSchema:
    """Explicit Finance/Admin approval — never alters original invoice totals silently."""
    return _record_finance_decision(
        exception_id=exception_id,
        decision="APPROVED",
        comments=payload.comments,
        user=user,
        db=db,
    )


@router.post("/exceptions/{exception_id}/reject", response_model=BillingExceptionSchema)
def reject_billing_exception(
    exception_id: str,
    payload: BillingApprovalDecisionRequest,
    user: UserModel = Depends(require_roles("finance", "admin")),
    db: Session = Depends(get_db),
) -> BillingExceptionSchema:
    """Explicit Finance/Admin rejection with full immutable audit trail."""
    return _record_finance_decision(
        exception_id=exception_id,
        decision="REJECTED",
        comments=payload.comments,
        user=user,
        db=db,
    )
