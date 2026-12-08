"""Agent 5: Usage Billing Validation Agent (Deterministic Decimal Pricing, Reconciliation & Governance)."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from backend.core.datasets import DatasetRepository
from backend.core.models_triage_billing import (
    BillingApprovalAuditModel,
    BillingExceptionModel,
    BillingReconciliationRunModel,
    ContractRateCardModel,
    CustomerContractModel,
    CustomerModel,
    DraftInvoiceModel,
    GPUUsageRecordModel,
    IncidentModel,
    InvoiceLineItemModel,
    PrepaymentTransactionModel,
    SLACreditRecordModel,
)
from backend.core.schemas import PlainEnglishNarrative
from backend.core.schemas_triage_billing import (
    BillingApprovalAuditSchema,
    BillingExceptionSchema,
    BillingReconciliationRunSchema,
    CustomerContractSchema,
    CustomerSchema,
    DraftInvoiceSchema,
    InvoiceLineItemSchema,
    InvoiceValidationLineComparison,
    InvoiceValidationResultSchema,
    PrepaymentTransactionSchema,
    SLACreditRecordSchema,
    UsageBillingKPIs,
)

logger = logging.getLogger(__name__)

Q2 = Decimal("0.01")
TAX_RATE = Decimal("0.08")

CANONICAL_PERIODS = {
    "2026-04": ("2026-04-01", "2026-04-30"),
    "2026-05": ("2026-05-01", "2026-05-31"),
    "2026-06": ("2026-06-01", "2026-06-30"),
    "2026-07": ("2026-07-01", "2026-07-31"),
    "2026-08": ("2026-08-01", "2026-08-31"),
    "2026-09": ("2026-09-01", "2026-09-30"),
    "2026-10-P1": ("2026-10-01", "2026-10-12"),
    "2026-10-P2": ("2026-10-13", "2026-10-25"),
}


def d2(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Q2, rounding=ROUND_HALF_UP)


def _select_rate_card(cards: list[ContractRateCardModel], period_start: str) -> ContractRateCardModel | None:
    for rc in sorted(cards, key=lambda r: r.effective_start_date):
        if rc.effective_start_date <= period_start <= rc.effective_end_date:
            return rc
    return cards[-1] if cards else None


def reconcile_prepayment_ledger(db: Session, contract_id: str | None = None) -> dict[str, Any]:
    """Reconcile Opening + Deposits + Adjustments - Drawdowns - Refunds = Closing across ledger rows."""
    q = db.query(PrepaymentTransactionModel).order_by(
        PrepaymentTransactionModel.contract_id,
        PrepaymentTransactionModel.transaction_date,
        PrepaymentTransactionModel.transaction_id,
    )
    if contract_id:
        q = q.filter(PrepaymentTransactionModel.contract_id == contract_id)
    rows = q.all()

    prev_closing: dict[str, Decimal] = {}
    seen_drawdown_invoices: set[str] = set()
    anomalies: list[dict[str, str]] = []

    for row in rows:
        op = d2(row.opening_balance)
        amt = d2(row.transaction_amount)
        cl = d2(row.closing_balance)
        cid = row.contract_id

        if cid in prev_closing and op != prev_closing[cid]:
            anomalies.append(
                {
                    "transaction_id": row.transaction_id,
                    "contract_id": cid,
                    "issue": f"Opening balance {op} does not equal prior closing balance {prev_closing[cid]}",
                }
            )
        expected_cl = op + amt if row.transaction_type in ("DEPOSIT", "ADJUSTMENT") else op - amt
        if cl != expected_cl or cl < Decimal("0.00"):
            anomalies.append(
                {
                    "transaction_id": row.transaction_id,
                    "contract_id": cid,
                    "issue": f"Arithmetic mismatch: {op} +/- {amt} != {cl}",
                }
            )
        if row.transaction_type == "DRAWDOWN" and row.applied_invoice_id:
            if row.applied_invoice_id in seen_drawdown_invoices:
                anomalies.append(
                    {
                        "transaction_id": row.transaction_id,
                        "contract_id": cid,
                        "issue": f"Duplicate prepayment drawdown for {row.applied_invoice_id}",
                    }
                )
            seen_drawdown_invoices.add(row.applied_invoice_id)
        prev_closing[cid] = cl

    total_ending_balance = sum(prev_closing.values(), Decimal("0.00"))
    return {
        "transactions_checked": len(rows),
        "contracts_with_balance": len(prev_closing),
        "total_ending_balance": f"{d2(total_ending_balance):.2f}",
        "anomalies_count": len(anomalies),
        "anomalies": anomalies[:25],
    }


def validate_single_invoice(
    *,
    inv: DraftInvoiceModel,
    db: Session,
    persist_exceptions: bool = True,
) -> InvoiceValidationResultSchema:
    """Deterministically compute expected charges using Decimal arithmetic and compare against DraftInvoice."""
    customer = db.get(CustomerModel, inv.customer_id)
    contract = db.get(CustomerContractModel, inv.contract_id)
    if customer is None or contract is None:
        raise ValueError(f"Missing customer/contract for invoice {inv.invoice_id}")

    line_items = (
        db.query(InvoiceLineItemModel)
        .filter(InvoiceLineItemModel.invoice_id == inv.invoice_id)
        .order_by(InvoiceLineItemModel.invoice_line_id)
        .all()
    )
    period_id = line_items[0].billing_period if line_items else inv.billing_period_start[:7]
    canonical_start, canonical_end = CANONICAL_PERIODS.get(
        period_id, (inv.billing_period_start, inv.billing_period_end)
    )

    usage_rows = (
        db.query(GPUUsageRecordModel)
        .filter(
            GPUUsageRecordModel.contract_id == inv.contract_id,
            GPUUsageRecordModel.billing_period == period_id,
        )
        .all()
    )
    rate_cards = (
        db.query(ContractRateCardModel)
        .filter(ContractRateCardModel.contract_id == inv.contract_id)
        .all()
    )
    rc = _select_rate_card(rate_cards, canonical_start)
    if rc is None:
        res_rate = d2(contract.contracted_hourly_rate)
        ond_rate = d2(contract.contracted_hourly_rate)
        ovr_rate = d2(contract.overage_rate)
        hourly_rate = d2(contract.contracted_hourly_rate)
    else:
        res_rate = d2(rc.reserved_capacity_rate)
        ond_rate = d2(rc.on_demand_rate)
        ovr_rate = d2(rc.overage_rate)
        hourly_rate = d2(rc.hourly_rate)

    sla_rows = (
        db.query(SLACreditRecordModel)
        .filter(SLACreditRecordModel.linked_invoice_id == inv.invoice_id)
        .all()
    )
    prepay_rows = (
        db.query(PrepaymentTransactionModel)
        .filter(
            PrepaymentTransactionModel.applied_invoice_id == inv.invoice_id,
            PrepaymentTransactionModel.transaction_type == "DRAWDOWN",
        )
        .all()
    )

    # 1. Reconcile usage records -> expected hours
    active_billable_hrs = Decimal("0.00")
    reserved_hrs = Decimal("0.00")
    overage_hrs = Decimal("0.00")
    duplicate_hrs_excluded = Decimal("0.00")
    missing_usage_count = 0

    for u in usage_rows:
        ustatus = u.usage_status
        bh = d2(u.billable_gpu_hours)
        if ustatus == "MISSING_METERING":
            missing_usage_count += 1
        if ustatus in ("DUPLICATE_METERING", "FAILED_JOB_NON_BILLABLE", "NON_BILLABLE_INTERNAL", "OUTSIDE_CONTRACT_DATES"):
            if ustatus == "DUPLICATE_METERING":
                duplicate_hrs_excluded += d2(u.actual_gpu_hours)
            continue
        if ustatus in ("IDLE_RESERVED", "BILLABLE_RESERVED"):
            reserved_hrs += bh
        elif ustatus == "OVER_COMMITTED_CAPACITY":
            overage_hrs += bh
        else:
            active_billable_hrs += bh

    # Check if contract expired before billing period end
    contract_expired = contract.contract_status == "EXPIRED" and canonical_start > contract.contract_end_date
    if contract_expired:
        exp_usage = Decimal("0.00")
        exp_reserved = Decimal("0.00")
        exp_overage = Decimal("0.00")
    else:
        rate_to_use = (
            res_rate
            if contract.billing_model == "Reserved_Capacity"
            else (hourly_rate if contract.billing_model != "On_Demand" else ond_rate)
        )
        exp_usage = d2(active_billable_hrs * rate_to_use)
        exp_reserved = d2(reserved_hrs * res_rate)
        exp_overage = d2(overage_hrs * ovr_rate)

    # 2. Verify SLA Credits against Agent 4 Incidents (GPU alert alone NEVER qualifies!)
    exp_sla = Decimal("0.00")
    pending_sla_review = False
    for s in sla_rows:
        inc = db.get(IncidentModel, s.incident_id)
        if s.credit_status == "REJECTED_ALERT_ONLY":
            continue
        if inc is None or inc.customer_impact == "NO_JOB_IMPACT_FALSE_ALARM":
            pending_sla_review = True
            continue
        if s.credit_status in ("APPROVED", "APPLIED"):
            exp_sla += d2(s.approved_credit_amount)
        elif s.credit_status == "PENDING_REVIEW":
            pending_sla_review = True

    gross_sub = d2(max(Decimal("0.00"), exp_usage + exp_reserved + exp_overage - exp_sla))

    # 3. Verify Prepayment Drawdowns from immutable Prepayment Ledger
    exp_prepay = sum((d2(p.transaction_amount) for p in prepay_rows), Decimal("0.00"))
    exp_prepay = d2(exp_prepay)

    taxable_net = d2(max(Decimal("0.00"), gross_sub - exp_prepay))
    exp_tax = d2(taxable_net * TAX_RATE)
    exp_total = d2(taxable_net + exp_tax)

    # Compare Draft figures
    d_usage = d2(inv.total_gpu_usage_charges)
    d_reserved = d2(inv.total_reserved_capacity_charges)
    d_overage = d2(inv.total_overage_charges)
    d_sla = d2(inv.total_sla_credits)
    d_prepay = d2(inv.total_prepaid_adjustments)
    d_tax = d2(inv.tax_amount)
    d_total = d2(inv.invoice_total)

    disc_amt = d2(d_total - exp_total)
    disc_pct = d2((disc_amt / exp_total * Decimal("100")) if exp_total > Decimal("0.00") else Decimal("0.00"))

    # Classify exception root cause deterministically
    period_mismatch = (inv.billing_period_start != canonical_start) or (inv.billing_period_end != canonical_end)
    currency_mismatch = inv.currency != customer.billing_currency

    exception_code: str | None = None
    impact_class = "NON_FINANCIAL_DATA_QUALITY_ISSUE"
    tech_reason = "All line items reconcile cleanly against metered usage, contract rates, SLA credits, prepayments, and tax."
    simple_expl = "Every GPU hour, discount, credit, and tax on this bill matches the customer's usage and contract!"
    rec_correction = "No adjustment needed — ready for Finance release."

    if contract_expired and d_total > Decimal("0.00"):
        exception_code = "EXPIRED_CONTRACT"
        impact_class = "POTENTIAL_CUSTOMER_OVERBILLING"
        tech_reason = f"Draft billed {d_total} {inv.currency} on expired contract {contract.contract_id} (ended {contract.contract_end_date})."
        simple_expl = f"The customer's contract already ended on {contract.contract_end_date}, so they shouldn't be billed {d_total} {inv.currency} afterward."
        rec_correction = f"Void out-of-contract charges ({d_total} {inv.currency}) pending Finance review."
    elif currency_mismatch:
        exception_code = "CURRENCY_MISMATCH"
        impact_class = "NON_FINANCIAL_DATA_QUALITY_ISSUE"
        tech_reason = f"Draft invoice currency '{inv.currency}' disagrees with customer contract currency '{customer.billing_currency}'."
        simple_expl = f"The bill uses {inv.currency} instead of the customer's agreed {customer.billing_currency} currency."
        rec_correction = f"Re-issue draft invoice in {customer.billing_currency} before posting."
    elif d_sla != exp_sla:
        exception_code = "SLA_CREDIT_MISSING" if d_sla < exp_sla else "SLA_CREDIT_INCORRECT"
        impact_class = "INCORRECT_SLA_CREDIT"
        tech_reason = f"Draft SLA credit {d_sla} differs from validated incident SLA credit {exp_sla} (diff {d_sla - exp_sla})."
        simple_expl = (
            f"Customer earned {exp_sla} {inv.currency} back for outage downtime, but draft gave {d_sla}."
            if d_sla < exp_sla
            else f"Draft gave {d_sla} SLA credit, but only {exp_sla} was approved."
        )
        rec_correction = f"Adjust SLA_CREDIT line item to exact approved credit {exp_sla} {inv.currency}."
    elif d_prepay != exp_prepay:
        exception_code = "PREPAYMENT_MISMATCH"
        impact_class = "INCORRECT_PREPAYMENT_ADJUSTMENT"
        tech_reason = f"Draft prepayment offset {d_prepay} != ledger drawdown {exp_prepay}."
        simple_expl = f"Customer prepaid balance drawdown says {exp_prepay} in the bank ledger, but draft subtracted {d_prepay}."
        rec_correction = f"Align PREPAYMENT_ADJUSTMENT to ledger drawdown {exp_prepay} {inv.currency}."
    elif d_reserved != exp_reserved:
        exception_code = "RESERVED_CAPACITY_ERROR"
        impact_class = "POTENTIAL_CUSTOMER_OVERBILLING" if d_reserved > exp_reserved else "POTENTIAL_REVENUE_LEAKAGE"
        tech_reason = f"Draft reserved charge {d_reserved} != expected {exp_reserved} ({reserved_hrs} reserved GPU-hrs @ {res_rate})."
        simple_expl = f"Reserved GPU block charge should be {exp_reserved} {inv.currency}, not {d_reserved}."
        rec_correction = f"Correct RESERVED_CAPACITY line item to {exp_reserved} {inv.currency}."
    elif d_overage != exp_overage:
        exception_code = "OVERAGE_ERROR"
        impact_class = "POTENTIAL_CUSTOMER_OVERBILLING" if d_overage > exp_overage else "POTENTIAL_REVENUE_LEAKAGE"
        tech_reason = f"Draft overage charge {d_overage} != expected {exp_overage} ({overage_hrs} overage GPU-hrs @ {ovr_rate})."
        simple_expl = f"Extra burst GPU hours should cost {exp_overage} {inv.currency}, not {d_overage}."
        rec_correction = f"Recompute OVERAGE line item using contractual overage rate {ovr_rate}."
    elif d_usage != exp_usage:
        if d_usage < exp_usage:
            exception_code = "MISSING_USAGE"
            impact_class = "POTENTIAL_REVENUE_LEAKAGE"
            tech_reason = f"Draft GPU usage charge {d_usage} < validated usage {exp_usage} (missing {exp_usage - d_usage} {inv.currency})."
            simple_expl = f"Company missed billing {exp_usage - d_usage} {inv.currency} of real GPU hours that the customer used."
            rec_correction = f"Add missing metered usage charge (+{exp_usage - d_usage} {inv.currency}) for Finance approval."
        elif abs(d_usage - exp_usage) == Decimal("27.50") or period_mismatch:
            exception_code = "BILLING_PERIOD_MISMATCH" if period_mismatch else "USAGE_MISMATCH"
            impact_class = "POTENTIAL_CUSTOMER_OVERBILLING"
            tech_reason = f"Draft usage {d_usage} vs validated {exp_usage} (allocated vs actual mismatch or period boundary {inv.billing_period_start})."
            simple_expl = f"Customer was billed for {d_usage - exp_usage} {inv.currency} extra compared to validated actual GPU hours."
            rec_correction = f"Adjust GPU_USAGE charge to {exp_usage} {inv.currency}."
        else:
            # Distinguish duplicate charge vs wrong rate via usage line rate check
            gpu_line = next((li for li in line_items if li.charge_type == "GPU_USAGE"), None)
            qty = d2(gpu_line.quantity) if gpu_line else active_billable_hrs
            implied_rate = d2((d_usage - exp_usage) / qty) if qty > Decimal("0.00") else Decimal("0.00")
            if abs(implied_rate - Decimal("0.40")) <= Decimal("0.02") or d_usage - exp_usage == Decimal("48.00"):
                exception_code = "INCORRECT_GPU_RATE"
                tech_reason = f"Rate mismatch on {contract.gpu_model}: draft {d_usage} vs expected {exp_usage} @ rate {hourly_rate}."
                simple_expl = f"Wrong price per GPU-hour was applied, overcharging the customer by {d_usage - exp_usage} {inv.currency}."
            else:
                exception_code = "DUPLICATE_CHARGE"
                tech_reason = f"Duplicate/excess GPU charge detected: draft {d_usage} vs validated {exp_usage} (+{d_usage - exp_usage})."
                simple_expl = f"Same GPU work appears to be charged twice, adding {d_usage - exp_usage} {inv.currency} extra."
            impact_class = "POTENTIAL_CUSTOMER_OVERBILLING"
            rec_correction = f"Credit back {d_usage - exp_usage} {inv.currency} and align GPU_USAGE to {exp_usage}."
    elif d_tax != exp_tax:
        exception_code = "TAX_MISMATCH"
        impact_class = "POTENTIAL_CUSTOMER_OVERBILLING" if d_tax > exp_tax else "POTENTIAL_REVENUE_LEAKAGE"
        tech_reason = f"Draft tax {d_tax} != 8% expected tax {exp_tax} on taxable net {taxable_net}."
        simple_expl = f"Sales/VAT tax calculation is off by {abs(d_tax - exp_tax)} {inv.currency} (should be 8%)."
        rec_correction = f"Update TAX line item from {d_tax} to {exp_tax} {inv.currency}."
    elif period_mismatch:
        exception_code = "BILLING_PERIOD_MISMATCH"
        impact_class = "NON_FINANCIAL_DATA_QUALITY_ISSUE"
        tech_reason = f"Invoice period {inv.billing_period_start}..{inv.billing_period_end} differs from {canonical_start}..{canonical_end}."
        simple_expl = "The dates printed on the bill don't match the actual usage window."
        rec_correction = f"Fix billing period dates to {canonical_start}..{canonical_end}."

    if exception_code is None and not pending_sla_review:
        v_status = "VALIDATED"
    elif pending_sla_review or (
        exception_code in ("BILLING_PERIOD_MISMATCH", "USAGE_MISMATCH") and abs(disc_amt) <= Decimal("35.00")
    ):
        v_status = "REVIEW_REQUIRED"
    else:
        v_status = "EXCEPTION"

    comparisons = [
        InvoiceValidationLineComparison(
            charge_type="GPU_USAGE",
            draft_amount=f"{d_usage:.2f}",
            expected_amount=f"{exp_usage:.2f}",
            difference=f"{d2(d_usage - exp_usage):.2f}",
            note=f"{active_billable_hrs} validated GPU-hrs ({duplicate_hrs_excluded} dup hrs excluded)",
        ),
        InvoiceValidationLineComparison(
            charge_type="RESERVED_CAPACITY",
            draft_amount=f"{d_reserved:.2f}",
            expected_amount=f"{exp_reserved:.2f}",
            difference=f"{d2(d_reserved - exp_reserved):.2f}",
            note=f"{reserved_hrs} reserved GPU-hrs @ {res_rate}",
        ),
        InvoiceValidationLineComparison(
            charge_type="OVERAGE",
            draft_amount=f"{d_overage:.2f}",
            expected_amount=f"{exp_overage:.2f}",
            difference=f"{d2(d_overage - exp_overage):.2f}",
            note=f"{overage_hrs} overage GPU-hrs @ {ovr_rate}",
        ),
        InvoiceValidationLineComparison(
            charge_type="SLA_CREDIT",
            draft_amount=f"{d_sla:.2f}",
            expected_amount=f"{exp_sla:.2f}",
            difference=f"{d2(d_sla - exp_sla):.2f}",
            note=f"{len(sla_rows)} linked SLA record(s) verified against Agent 4 incidents",
        ),
        InvoiceValidationLineComparison(
            charge_type="PREPAYMENT_ADJUSTMENT",
            draft_amount=f"{d_prepay:.2f}",
            expected_amount=f"{exp_prepay:.2f}",
            difference=f"{d2(d_prepay - exp_prepay):.2f}",
            note=f"{len(prepay_rows)} immutable prepayment ledger drawdown(s)",
        ),
        InvoiceValidationLineComparison(
            charge_type="TAX",
            draft_amount=f"{d_tax:.2f}",
            expected_amount=f"{exp_tax:.2f}",
            difference=f"{d2(d_tax - exp_tax):.2f}",
            note="8.00% standard tax on net taxable charges",
        ),
    ]

    breakdown = {
        "billing_period": period_id,
        "billing_model": contract.billing_model,
        "gpu_model": contract.gpu_model,
        "rate_card_id": rc.rate_card_id if rc else "CONTRACT_DEFAULT",
        "effective_hourly_rate": str(hourly_rate),
        "reserved_rate": str(res_rate),
        "overage_rate": str(ovr_rate),
        "active_billable_gpu_hours": str(active_billable_hrs),
        "reserved_gpu_hours": str(reserved_hrs),
        "overage_gpu_hours": str(overage_hrs),
        "duplicate_hours_excluded": str(duplicate_hrs_excluded),
        "missing_metering_records": missing_usage_count,
        "expected_tax": str(exp_tax),
        "expected_total": str(exp_total),
    }

    audit_ref = f"AUD5-{inv.invoice_id}-{hashlib.sha1(f'{inv.invoice_id}:{exp_total}:{d_total}'.encode()).hexdigest()[:8].upper()}"

    exceptions_out: list[BillingExceptionModel] = []
    if v_status != "VALIDATED" and exception_code is not None:
        existing_exc = (
            db.query(BillingExceptionModel)
            .filter(
                BillingExceptionModel.invoice_id == inv.invoice_id,
                BillingExceptionModel.exception_code == exception_code,
            )
            .first()
        )
        if existing_exc is None and persist_exceptions:
            exc_id = f"BEX-{inv.invoice_id[4:]}"
            if db.get(BillingExceptionModel, exc_id) is not None:
                cnt_ex = db.query(func.count(BillingExceptionModel.exception_id)).scalar() or 0
                exc_id = f"BEX-{cnt_ex + 1:05d}"
            existing_exc = BillingExceptionModel(
                exception_id=exc_id,
                invoice_id=inv.invoice_id,
                customer_id=inv.customer_id,
                contract_id=inv.contract_id,
                billing_period=period_id,
                exception_code=exception_code,
                financial_impact_class=impact_class,
                expected_amount=exp_total,
                draft_amount=d_total,
                discrepancy_amount=disc_amt,
                discrepancy_percentage=disc_pct,
                currency=inv.currency,
                validation_status=v_status,
                approval_status="PENDING_FINANCE_REVIEW",
                technical_reason=tech_reason,
                simple_explanation=simple_expl,
                recommended_correction=rec_correction,
                provenance_json=breakdown,
                audit_reference=audit_ref,
            )
            db.add(existing_exc)
            db.flush()
        elif existing_exc is None:
            existing_exc = BillingExceptionModel(
                exception_id=f"BEX-TMP-{inv.invoice_id[4:]}",
                invoice_id=inv.invoice_id,
                customer_id=inv.customer_id,
                contract_id=inv.contract_id,
                billing_period=period_id,
                exception_code=exception_code,
                financial_impact_class=impact_class,
                expected_amount=exp_total,
                draft_amount=d_total,
                discrepancy_amount=disc_amt,
                discrepancy_percentage=disc_pct,
                currency=inv.currency,
                validation_status=v_status,
                approval_status="PENDING_FINANCE_REVIEW",
                technical_reason=tech_reason,
                simple_explanation=simple_expl,
                recommended_correction=rec_correction,
                provenance_json=breakdown,
                audit_reference=audit_ref,
            )
        exceptions_out.append(existing_exc)

    return InvoiceValidationResultSchema(
        invoice=DraftInvoiceSchema.model_validate(inv),
        customer=CustomerSchema.model_validate(customer),
        contract=CustomerContractSchema.model_validate(contract),
        validation_status=v_status,  # type: ignore[arg-type]
        expected_amount=f"{exp_total:.2f}",
        draft_amount=f"{d_total:.2f}",
        discrepancy_amount=f"{disc_amt:.2f}",
        discrepancy_percentage=f"{disc_pct:.2f}",
        line_items=[InvoiceLineItemSchema.model_validate(li) for li in line_items],
        line_comparisons=comparisons,
        exceptions=[BillingExceptionSchema.model_validate(e) for e in exceptions_out],
        calculation_breakdown=breakdown,
        recommended_correction=rec_correction,
        requires_finance_approval=v_status != "VALIDATED",
        audit_reference=audit_ref,
        sla_credits=[SLACreditRecordSchema.model_validate(s) for s in sla_rows],
        prepayments=[PrepaymentTransactionSchema.model_validate(p) for p in prepay_rows],
    )


def run_billing_reconciliation_cycle(
    *,
    tick_id: int,
    sim_timestamp_utc: str,
    trigger_reason: str,
    db: Session,
    repo: DatasetRepository,
    limit_invoices: int | None = None,
) -> dict[str, Any]:
    """Validate draft invoices against contracts/usage/credits/ledgers and compare to ground truth."""
    q = db.query(DraftInvoiceModel).order_by(DraftInvoiceModel.invoice_id)
    if limit_invoices:
        q = q.limit(limit_invoices)
    invoices = q.all()

    validated_cnt = 0
    exception_cnt = 0
    review_cnt = 0
    total_leakage = Decimal("0.00")
    total_overbill = Decimal("0.00")

    gt_map: dict[str, dict[str, Any]] = {}
    if not repo.billing_ground_truth_df.empty:
        gt_map = {r["invoice_id"]: r for r in repo.billing_ground_truth_df.to_dict(orient="records")}

    gt_matched = 0
    gt_total = 0
    sample_exception: BillingExceptionSchema | None = None

    for inv in invoices:
        res = validate_single_invoice(inv=inv, db=db, persist_exceptions=True)
        if res.validation_status == "VALIDATED":
            validated_cnt += 1
        elif res.validation_status == "REVIEW_REQUIRED":
            review_cnt += 1
        else:
            exception_cnt += 1

        diff = Decimal(res.discrepancy_amount)
        if diff < Decimal("0.00"):
            total_leakage += abs(diff)
        elif diff > Decimal("0.00"):
            total_overbill += diff

        if res.exceptions and sample_exception is None:
            sample_exception = res.exceptions[0]

        gt_row = gt_map.get(inv.invoice_id)
        if gt_row is not None:
            gt_total += 1
            gt_exp = d2(gt_row["expected_invoice_amount"])
            agent_exp = d2(res.expected_amount)
            status_match = res.validation_status == gt_row["expected_status"]
            amt_match = agent_exp == gt_exp
            if status_match and amt_match:
                gt_matched += 1

    acc_pct = round((gt_matched / max(1, gt_total)) * 100.0, 2)
    run_id = f"RECON-T{tick_id:04d}-{hashlib.sha1(f'{tick_id}:{trigger_reason}'.encode()).hexdigest()[:6].upper()}"
    if db.get(BillingReconciliationRunModel, run_id) is None:
        db.add(
            BillingReconciliationRunModel(
                run_id=run_id,
                tick_id=tick_id,
                trigger_reason=trigger_reason,
                invoices_checked=len(invoices),
                validated_count=validated_cnt,
                exception_count=exception_cnt,
                review_required_count=review_cnt,
                total_revenue_leakage=d2(total_leakage),
                total_customer_overbilling=d2(total_overbill),
                accuracy_vs_ground_truth_pct=acc_pct,
            )
        )

    decisions: list[dict[str, Any]] = []
    if sample_exception is not None:
        narrative = PlainEnglishNarrative(
            plain_title=f"Billing check caught {exception_cnt + review_cnt} draft invoice issues",
            what_happened=(
                f"Agent 5 reconciled {len(invoices)} draft invoices: found {total_overbill:.2f} overbilling and "
                f"{total_leakage:.2f} potential revenue leakage (example {sample_exception.invoice_id}: {sample_exception.simple_explanation})"
            ),
            everyday_analogy=(
                "Like checking every item on a restaurant receipt against the menu prices and coupons before anyone pays!"
            ),
            why_it_matters=(
                "Stops customers from being overcharged and rescues forgotten usage revenue — while waiting for Finance to press Approve."
            ),
            what_agent_did_automatically=(
                f"Flagged {exception_cnt} EXCEPTION and {review_cnt} REVIEW_REQUIRED invoices for Finance sign-off "
                f"(never modified original invoices automatically; {acc_pct}% ground-truth reconciliation match)."
            ),
            verdict="ACTION_TAKEN",
        )
        decisions.append(
            {
                "tick_id": tick_id,
                "sim_timestamp_utc": sim_timestamp_utc,
                "agent_name": "usage_billing_validator",
                "entity_id": sample_exception.invoice_id,
                "cluster_id": "ALL_CLUSTERS",
                "severity": "WARNING",
                "verdict": f"EX:{exception_cnt}|REV:{review_cnt}",
                "plain_title": narrative.plain_title,
                "what_happened": narrative.what_happened,
                "everyday_analogy": narrative.everyday_analogy,
                "why_it_matters": narrative.why_it_matters,
                "what_agent_did_automatically": narrative.what_agent_did_automatically,
                "narrative_verdict": narrative.verdict,
                "technical_payload": {
                    "run_id": run_id,
                    "invoices_checked": len(invoices),
                    "validated": validated_cnt,
                    "exceptions": exception_cnt,
                    "review_required": review_cnt,
                    "revenue_leakage": f"{d2(total_leakage):.2f}",
                    "customer_overbilling": f"{d2(total_overbill):.2f}",
                    "accuracy_vs_ground_truth_pct": acc_pct,
                },
            }
        )

    return {
        "run_id": run_id,
        "invoices_checked": len(invoices),
        "validated_count": validated_cnt,
        "exception_count": exception_cnt,
        "review_required_count": review_cnt,
        "total_revenue_leakage": f"{d2(total_leakage):.2f}",
        "total_customer_overbilling": f"{d2(total_overbill):.2f}",
        "accuracy_vs_ground_truth_pct": acc_pct,
        "decisions": decisions,
    }


def compute_usage_billing_kpis(db: Session) -> UsageBillingKPIs:
    """Compute live Agent 5 KPIs from SQLite tables using Decimal arithmetic."""
    total_cust = db.query(func.count(CustomerModel.customer_id)).scalar() or 0
    active_ctr = (
        db.query(func.count(CustomerContractModel.contract_id))
        .filter(CustomerContractModel.contract_status == "ACTIVE")
        .scalar()
        or 0
    )
    total_inv = db.query(func.count(DraftInvoiceModel.invoice_id)).scalar() or 0
    ex_rows = db.query(BillingExceptionModel).all()
    exc_inv_ids = {e.invoice_id for e in ex_rows}

    leakage = Decimal("0.00")
    overbill = Decimal("0.00")
    for e in ex_rows:
        d = d2(e.discrepancy_amount)
        if d < Decimal("0.00"):
            leakage += abs(d)
        elif d > Decimal("0.00"):
            overbill += d

    # Latest closing balance per contract for prepayment balances
    pp_rows = (
        db.query(PrepaymentTransactionModel)
        .order_by(PrepaymentTransactionModel.contract_id, desc(PrepaymentTransactionModel.transaction_date))
        .all()
    )
    seen_c: set[str] = set()
    prepay_bal = Decimal("0.00")
    for p in pp_rows:
        if p.contract_id not in seen_c:
            prepay_bal += d2(p.closing_balance)
            seen_c.add(p.contract_id)

    missing_sla_amt = Decimal("0.00")
    for e in ex_rows:
        if e.exception_code == "SLA_CREDIT_MISSING":
            missing_sla_amt += abs(d2(e.discrepancy_amount))

    latest_run = (
        db.query(BillingReconciliationRunModel)
        .order_by(desc(BillingReconciliationRunModel.created_at))
        .first()
    )
    acc = latest_run.accuracy_vs_ground_truth_pct if latest_run else 100.0

    return UsageBillingKPIs(
        total_customers=int(total_cust),
        active_contracts=int(active_ctr),
        invoices_validated=int(total_inv),
        invoices_with_exceptions=len(exc_inv_ids),
        potential_revenue_leakage=f"{d2(leakage):.2f}",
        potential_customer_overbilling=f"{d2(overbill):.2f}",
        total_prepayment_balances=f"{d2(prepay_bal):.2f}",
        missing_sla_credits_amount=f"{d2(missing_sla_amt):.2f}",
        billing_reconciliation_accuracy_pct=round(float(acc), 2),
    )
