"""Comprehensive dataset integrity validator for Agent 4 & Agent 5 datasets.

Validates:
- Primary key uniqueness
- Foreign key integrity
- Existing infrastructure references (clusters, racks, nodes, GPUs, CDUs)
- Customer-contract relationships
- GPU-job relationships
- Alert-incident relationships
- Ticket-incident relationships
- Incident-SLA credit relationships
- Usage-to-invoice reconciliation
- Invoice-to-line-item exact Decimal reconciliation
- Prepayment ledger mathematical balance chain
- Contract effective dates & pricing validity
- Billing ground-truth correctness
- Timestamp consistency
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def _d(v) -> Decimal:
    return Decimal(str(v)).quantize(Decimal("0.01"))


def validate_all(dataset_dir: Path = WORKSPACE_ROOT) -> tuple[bool, list[dict[str, str]]]:
    checks: list[dict[str, str]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    # Load existing 6 datasets
    topo = pd.read_csv(dataset_dir / "coreweave_topology_firmware_baselines.csv")
    jobs = pd.read_csv(dataset_dir / "coreweave_active_job_schedules.csv")

    valid_clusters = set(topo["cluster_id"].astype(str))
    valid_racks = set(topo["rack_id"].astype(str))
    valid_nodes = set(topo["node_id"].astype(str))
    valid_cdus = set(topo["cdu_id"].astype(str))
    valid_jobs = set(jobs["job_id"].astype(str)) | {"IDLE_NO_JOB"}

    # Load Agent 4 datasets
    alerts = pd.read_csv(dataset_dir / "coreweave_alert_events.csv", keep_default_na=False)
    incidents = pd.read_csv(dataset_dir / "coreweave_incident_history.csv", keep_default_na=False)
    runbooks = pd.read_csv(dataset_dir / "coreweave_runbooks.csv", keep_default_na=False)
    ownership = pd.read_csv(dataset_dir / "coreweave_resource_ownership.csv", keep_default_na=False)
    maint = pd.read_csv(dataset_dir / "coreweave_maintenance_windows.csv", keep_default_na=False)
    tickets = pd.read_csv(dataset_dir / "coreweave_repair_ticket_history.csv", keep_default_na=False)

    # Load Agent 5 datasets
    customers = pd.read_csv(dataset_dir / "coreweave_customer_master.csv", keep_default_na=False)
    contracts = pd.read_csv(dataset_dir / "coreweave_customer_contracts.csv", keep_default_na=False)
    rate_cards = pd.read_csv(dataset_dir / "coreweave_contract_rate_cards.csv", keep_default_na=False)
    usage = pd.read_csv(dataset_dir / "coreweave_gpu_usage_metering.csv", keep_default_na=False)
    sla = pd.read_csv(dataset_dir / "coreweave_sla_credit_records.csv", keep_default_na=False)
    prepay = pd.read_csv(dataset_dir / "coreweave_prepayment_ledger.csv", keep_default_na=False)
    invoices = pd.read_csv(dataset_dir / "coreweave_draft_invoices.csv", keep_default_na=False)
    lines = pd.read_csv(dataset_dir / "coreweave_invoice_line_items.csv", keep_default_na=False)
    gt = pd.read_csv(dataset_dir / "coreweave_billing_validation_ground_truth.csv", keep_default_na=False)

    # 1. Primary key uniqueness
    pk_specs = [
        ("coreweave_alert_events", alerts, "alert_id"),
        ("coreweave_alert_events.event_id", alerts, "event_id"),
        ("coreweave_incident_history", incidents, "incident_id"),
        ("coreweave_runbooks", runbooks, "runbook_id"),
        ("coreweave_resource_ownership", ownership, "owner_id"),
        ("coreweave_maintenance_windows", maint, "maintenance_window_id"),
        ("coreweave_repair_ticket_history", tickets, "ticket_id"),
        ("coreweave_customer_master", customers, "customer_id"),
        ("coreweave_customer_contracts", contracts, "contract_id"),
        ("coreweave_contract_rate_cards", rate_cards, "rate_card_id"),
        ("coreweave_gpu_usage_metering", usage, "usage_record_id"),
        ("coreweave_sla_credit_records", sla, "sla_credit_id"),
        ("coreweave_prepayment_ledger", prepay, "transaction_id"),
        ("coreweave_draft_invoices", invoices, "invoice_id"),
        ("coreweave_invoice_line_items", lines, "invoice_line_id"),
        ("coreweave_billing_validation_ground_truth", gt, "validation_case_id"),
    ]
    for label, df, col in pk_specs:
        is_uniq = df[col].is_unique and (df[col].astype(str) != "").all()
        record(f"PK Unique: {label}.{col}", bool(is_uniq), f"{len(df)} rows, unique={df[col].nunique()}")

    # 2. Existing infrastructure references
    infra_bad = (
        (~alerts["cluster_id"].isin(valid_clusters)).sum()
        + (~alerts["rack_id"].isin(valid_racks)).sum()
        + (~alerts["node_id"].isin(valid_nodes)).sum()
        + (~alerts["cdu_id"].isin(valid_cdus)).sum()
        + (~incidents["cluster_id"].isin(valid_clusters)).sum()
        + (~incidents["node_id"].isin(valid_nodes)).sum()
        + (~usage["cluster_id"].isin(valid_clusters)).sum()
        + (~usage["rack_id"].isin(valid_racks)).sum()
        + (~usage["node_id"].isin(valid_nodes)).sum()
    )
    record("Existing Infrastructure FK Integrity", infra_bad == 0, f"mismatched_refs={int(infra_bad)}")

    # 3. GPU-job relationships
    job_bad = (~alerts["active_job_id"].isin(valid_jobs)).sum() + (~usage["active_job_id"].isin(valid_jobs)).sum()
    gpu_fmt_bad = (~usage["gpu_id"].str.match(r"^cw-node-\d{3}-gpu-[0-7]$")).sum()
    record("GPU-to-Job FK Integrity", job_bad == 0 and gpu_fmt_bad == 0, f"bad_jobs={int(job_bad)}, bad_gpu_fmt={int(gpu_fmt_bad)}")

    # 4. Alert-to-incident relationships & Ticket-to-incident relationships
    inc_ids = set(incidents["incident_id"])
    non_empty_inc = alerts[alerts["incident_id"] != ""]
    bad_alert_inc = (~non_empty_inc["incident_id"].isin(inc_ids)).sum()
    inc_with_alerts = set(non_empty_inc["incident_id"])
    missing_alert_inc = len(inc_ids - inc_with_alerts)
    bad_tkt_inc = (~tickets["incident_id"].isin(inc_ids)).sum()
    record(
        "Alert <-> Incident & Ticket -> Incident FK",
        bad_alert_inc == 0 and missing_alert_inc == 0 and bad_tkt_inc == 0,
        f"bad_alert_inc={int(bad_alert_inc)}, unlinked_incidents={missing_alert_inc}, bad_tkt_inc={int(bad_tkt_inc)}",
    )

    # 5. Maintenance windows timestamp consistency
    mw_bad_ts = (pd.to_datetime(maint["end_time"]) <= pd.to_datetime(maint["start_time"])).sum()
    record("Maintenance Window Timestamps", mw_bad_ts == 0, f"invalid_intervals={int(mw_bad_ts)}")

    # 6. Customer <-> Contract <-> Rate Card relationships
    cust_ids = set(customers["customer_id"])
    ctr_ids = set(contracts["contract_id"])
    bad_ctr_cust = (~contracts["customer_id"].isin(cust_ids)).sum()
    bad_rc_ctr = (~rate_cards["contract_id"].isin(ctr_ids)).sum()
    bad_rc_dates = (pd.to_datetime(rate_cards["effective_end_date"]) < pd.to_datetime(rate_cards["effective_start_date"])).sum()
    bad_rates = (rate_cards["hourly_rate"].apply(_d) <= Decimal("0.00")).sum()
    record(
        "Customer-Contract-RateCard Integrity",
        bad_ctr_cust == 0 and bad_rc_ctr == 0 and bad_rc_dates == 0 and bad_rates == 0,
        f"bad_cust={int(bad_ctr_cust)}, bad_rc={int(bad_rc_ctr)}, bad_dates={int(bad_rc_dates)}, bad_rates={int(bad_rates)}",
    )

    # 7. Incident <-> SLA Credit relationship & non-alert-only rule
    inv_ids = set(invoices["invoice_id"])
    bad_sla_inc = (~sla["incident_id"].isin(inc_ids)).sum()
    bad_sla_inv = (~sla["linked_invoice_id"].isin(inv_ids)).sum()
    alert_only_ok = (sla[sla["credit_status"] == "REJECTED_ALERT_ONLY"]["approved_credit_amount"].apply(_d) == Decimal("0.00")).all()
    record(
        "SLA Credit -> Incident & Invoice FK + Alert-Only Gate",
        bad_sla_inc == 0 and bad_sla_inv == 0 and bool(alert_only_ok),
        f"bad_inc={int(bad_sla_inc)}, bad_inv={int(bad_sla_inv)}, rejected_zero_credit={bool(alert_only_ok)}",
    )

    # 8. Invoice-to-Line-Item exact Decimal reconciliation
    lines_sum = lines.groupby("invoice_id")["line_amount"].apply(lambda s: sum(_d(x) for x in s)).to_dict()
    inv_reconcile_errors = 0
    for r in invoices.to_dict(orient="records"):
        inv_id = r["invoice_id"]
        tot = _d(r["invoice_total"])
        lsum = lines_sum.get(inv_id, Decimal("0.00"))
        if tot != lsum:
            inv_reconcile_errors += 1
    record(
        "Invoice <-> Line-Item Exact Decimal Sum",
        inv_reconcile_errors == 0,
        f"checked={len(invoices)} invoices, mismatches={inv_reconcile_errors}",
    )

    # 9. Usage-to-invoice contract/period coverage
    u_keys = set(zip(usage["customer_id"], usage["contract_id"], usage["billing_period"]))
    missing_usage_refs = sum(
        1 for il in lines[lines["usage_record_reference"] != ""]["usage_record_reference"] if il not in set(usage["usage_record_id"])
    )
    record(
        "Usage-to-Invoice Reference Integrity",
        len(u_keys) == len(invoices) and missing_usage_refs == 0,
        f"usage_contract_periods={len(u_keys)}, invoices={len(invoices)}, bad_line_refs={missing_usage_refs}",
    )

    # 10. Prepayment ledger mathematical balance chain
    pp_math_errors = 0
    prev_closing: dict[str, Decimal] = {}
    for row in prepay.to_dict(orient="records"):
        cid = row["contract_id"]
        op = _d(row["opening_balance"])
        amt = _d(row["transaction_amount"])
        cl = _d(row["closing_balance"])
        ttype = row["transaction_type"]
        if cid in prev_closing and op != prev_closing[cid]:
            pp_math_errors += 1
        expected_cl = op + amt if ttype in ("DEPOSIT", "ADJUSTMENT") else op - amt
        if cl != expected_cl or cl < Decimal("0.00"):
            pp_math_errors += 1
        if row["applied_invoice_id"] and row["applied_invoice_id"] not in inv_ids:
            pp_math_errors += 1
        prev_closing[cid] = cl
    record(
        "Prepayment Ledger Arithmetic Chain",
        pp_math_errors == 0,
        f"transactions={len(prepay)}, math_or_chain_errors={pp_math_errors}",
    )

    # 11. Billing Ground Truth completeness & exact math
    gt_bad = 0
    inv_totals = {r["invoice_id"]: _d(r["invoice_total"]) for r in invoices.to_dict(orient="records")}
    for r in gt.to_dict(orient="records"):
        if r["invoice_id"] not in inv_totals:
            gt_bad += 1
            continue
        draft_amt = _d(r["draft_invoice_amount"])
        exp_amt = _d(r["expected_invoice_amount"])
        disc = _d(r["discrepancy_amount"])
        if draft_amt != inv_totals[r["invoice_id"]] or (draft_amt - exp_amt) != disc:
            gt_bad += 1
    record(
        "Billing Ground Truth Reconciliation",
        len(gt) == len(invoices) and gt_bad == 0,
        f"gt_rows={len(gt)}, errors={gt_bad}, exceptions={int((gt['expected_status'] != 'VALIDATED').sum())}",
    )

    # 12. Timestamp ordering sanity (usage end > usage start; resolved_at >= first_detected_at)
    bad_u_ts = (pd.to_datetime(usage["usage_end_time"]) <= pd.to_datetime(usage["usage_start_time"])).sum()
    res_inc = incidents[incidents["resolved_at"] != ""]
    bad_inc_ts = (pd.to_datetime(res_inc["resolved_at"]) < pd.to_datetime(res_inc["first_detected_at"])).sum()
    record(
        "Timestamp Consistency (Usage & Incidents)",
        bad_u_ts == 0 and bad_inc_ts == 0,
        f"bad_usage_ts={int(bad_u_ts)}, bad_inc_ts={int(bad_inc_ts)}",
    )

    all_ok = all(c["status"] == "PASS" for c in checks)
    return all_ok, checks


def main() -> None:
    ok, checks = validate_all(WORKSPACE_ROOT)
    print(json.dumps({"all_passed": ok, "checks": checks}, indent=2))
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
