"""Comprehensive unit, Decimal accuracy, ground-truth benchmark & RBAC tests for Agent 5."""

from __future__ import annotations

from decimal import Decimal

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.agents.usage_billing import (
    reconcile_prepayment_ledger,
    run_billing_reconciliation_cycle,
    validate_single_invoice,
)
from backend.core.database import Base
from backend.core.datasets import get_dataset_repo
from backend.core.models_triage_billing import DraftInvoiceModel, SLACreditRecordModel
from backend.core.seed_triage_billing import seed_agent4_agent5_tables


def _fresh_billing_db():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    import backend.core.models_triage_billing  # noqa: F401

    Base.metadata.create_all(bind=eng)
    SessionCls = sessionmaker(bind=eng)
    db = SessionCls()
    repo = get_dataset_repo()
    seed_agent4_agent5_tables(db, repo)
    return db, repo


def test_agent5_full_ground_truth_reconciliation_and_decimal_accuracy():
    db, repo = _fresh_billing_db()
    with db:
        summary = run_billing_reconciliation_cycle(
            tick_id=1,
            sim_timestamp_utc="2026-10-25 18:00:00",
            trigger_reason="PYTEST_FULL_BENCHMARK",
            db=db,
            repo=repo,
            limit_invoices=None,
        )
        db.commit()

        assert summary["invoices_checked"] == 1200
        # Verify real reproducible accuracy against coreweave_billing_validation_ground_truth.csv
        assert summary["accuracy_vs_ground_truth_pct"] >= 95.0
        assert Decimal(summary["total_revenue_leakage"]) > Decimal("0.00")
        assert Decimal(summary["total_customer_overbilling"]) > Decimal("0.00")

        # Verify every ground truth category validates deterministically
        gt_df = pd.read_csv("coreweave_billing_validation_ground_truth.csv", keep_default_na=False)
        for cat in [
            "NONE_VALIDATED",
            "DUPLICATE_CHARGE",
            "INCORRECT_GPU_RATE",
            "MISSING_USAGE",
            "SLA_CREDIT_MISSING",
            "PREPAYMENT_MISMATCH",
            "EXPIRED_CONTRACT",
            "CURRENCY_MISMATCH",
            "TAX_MISMATCH",
        ]:
            sample_row = gt_df[gt_df["discrepancy_category"] == cat].iloc[0]
            inv = db.get(DraftInvoiceModel, sample_row["invoice_id"])
            res = validate_single_invoice(inv=inv, db=db, persist_exceptions=False)
            if cat == "NONE_VALIDATED":
                assert res.validation_status == "VALIDATED"
                assert Decimal(res.discrepancy_amount) == Decimal("0.00")
            else:
                assert res.validation_status != "VALIDATED", f"Expected non-VALIDATED for {cat}"
                assert len(res.exceptions) >= 1

        # Verify GPU alert alone NEVER qualifies for SLA credit
        rejected_sla = (
            db.query(SLACreditRecordModel)
            .filter(SLACreditRecordModel.credit_status == "REJECTED_ALERT_ONLY")
            .first()
        )
        assert rejected_sla is not None
        assert Decimal(str(rejected_sla.approved_credit_amount)) == Decimal("0.00")

        # Prepayment ledger arithmetic reconciliation
        pp = reconcile_prepayment_ledger(db)
        assert pp["anomalies_count"] == 0
        assert pp["transactions_checked"] >= 1000


def test_agent5_api_and_finance_rbac_governance(app_client):
    # Sign in as Operator first -> Operator CANNOT approve/reject financial exceptions (403)
    op_in = app_client.post(
        "/api/auth/signin",
        json={"email": "demo@coreweave-ai.ops", "password": "DemoOperator!2026"},
    )
    assert op_in.status_code == 200
    op_headers = {"Authorization": f"Bearer {op_in.json()['access_token']}"}

    ov = app_client.get("/api/usage-billing/overview", headers=op_headers)
    assert ov.status_code == 200
    data = ov.json()
    assert data["kpis"]["total_customers"] == 120
    assert data["kpis"]["active_contracts"] >= 130
    assert data["kpis"]["invoices_validated"] == 1200
    assert len(data["exceptions"]) > 0

    ex = data["exceptions"][0]
    inv_before = app_client.get(f"/api/usage-billing/invoices/{ex['invoice_id']}", headers=op_headers).json()

    r_op_approve = app_client.post(
        f"/api/usage-billing/exceptions/{ex['exception_id']}/approve",
        json={"comments": "Operator attempt should fail"},
        headers=op_headers,
    )
    assert r_op_approve.status_code == 403

    # Sign in as Finance Controller -> CAN approve & reject cleanly
    fin_in = app_client.post("/api/auth/demo-finance")
    assert fin_in.status_code == 200
    assert fin_in.json()["user"]["role"] == "finance"
    fin_headers = {"Authorization": f"Bearer {fin_in.json()['access_token']}"}

    r_fin_approve = app_client.post(
        f"/api/usage-billing/exceptions/{ex['exception_id']}/approve",
        json={"comments": "Verified Decimal calculation and approved credit memo"},
        headers=fin_headers,
    )
    assert r_fin_approve.status_code == 200
    assert r_fin_approve.json()["approval_status"] == "APPROVED"

    # Original draft invoice total MUST remain untouched (non-destructive governance)
    inv_after = app_client.get(f"/api/usage-billing/invoices/{ex['invoice_id']}", headers=fin_headers).json()
    assert inv_after["invoice"]["invoice_total"] == inv_before["invoice"]["invoice_total"]

    # Reject second exception cleanly and confirm audit trail
    if len(data["exceptions"]) > 1:
        ex2 = data["exceptions"][1]
        r_fin_rej = app_client.post(
            f"/api/usage-billing/exceptions/{ex2['exception_id']}/reject",
            json={"comments": "Deferred pending customer contract addendum"},
            headers=fin_headers,
        )
        assert r_fin_rej.status_code == 200
        assert r_fin_rej.json()["approval_status"] == "REJECTED"

    r_rep = app_client.get("/api/usage-billing/reports", headers=fin_headers)
    assert r_rep.status_code == 200
    assert len(r_rep.json()["approval_audit"]) >= 1
