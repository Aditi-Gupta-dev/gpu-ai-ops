"""Deterministic synthetic dataset generator for Agent 5 (Usage Billing Validation Agent).

Generates all 9 billing CSV datasets using exact Decimal arithmetic and links them strictly
to existing CoreWeave topology, active jobs, and Agent 4 incident records:
  1. coreweave_customer_master.csv
  2. coreweave_customer_contracts.csv
  3. coreweave_contract_rate_cards.csv
  4. coreweave_gpu_usage_metering.csv
  5. coreweave_sla_credit_records.csv
  6. coreweave_prepayment_ledger.csv
  7. coreweave_draft_invoices.csv
  8. coreweave_invoice_line_items.csv
  9. coreweave_billing_validation_ground_truth.csv

All figures are synthetic test data for software verification (not proprietary CoreWeave records).
"""

from __future__ import annotations

import argparse
import os
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import pandas as pd

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
Q2 = Decimal("0.01")
Q4 = Decimal("0.0001")


def d2(val: Decimal | float | str | int) -> Decimal:
    return Decimal(str(val)).quantize(Q2, rounding=ROUND_HALF_UP)


def d4(val: Decimal | float | str | int) -> Decimal:
    return Decimal(str(val)).quantize(Q4, rounding=ROUND_HALF_UP)


@dataclass
class Agent5DatasetConfig:
    seed: int = int(os.getenv("CW_DATASET_SEED", "20261205"))
    target_customers: int = int(os.getenv("CW_AGENT5_CUSTOMERS", "120"))
    target_contracts: int = int(os.getenv("CW_AGENT5_CONTRACTS", "150"))
    target_usage_rows: int = int(os.getenv("CW_AGENT5_USAGE_ROWS", "18000"))
    output_dir: Path = WORKSPACE_ROOT


COMPANY_PREFIXES = [
    "Aether", "Helios", "Cortex", "Nebula", "Quantum", "Vertex", "Lumen", "Stratos",
    "Hyperion", "Axiom", "Vector", "Chronos", "DeepScale", "Tensor", "Fusion", "Cobalt",
    "Vanguard", "Boreal", "Synapse", "Horizon", "Solstice", "Orion", "Titan", "Polaris",
]
COMPANY_SUFFIXES = [
    "AI Labs", "Compute Systems", "Robotics", "Genomics", "Intelligence",
    "Foundation Models", "Cloud HPC", "BioCompute", "Autonomous", "Research",
]
SEGMENTS = ["Enterprise", "AI_Research", "Startup", "High_Performance_Computing"]

GPU_BASE_RATES = {
    "H100_SXM5_80GB": {"reserved": Decimal("1.95"), "ondemand": Decimal("2.65"), "overage": Decimal("2.95")},
    "H200_SXM_141GB": {"reserved": Decimal("2.75"), "ondemand": Decimal("3.55"), "overage": Decimal("3.95")},
    "GB200_NVL72": {"reserved": Decimal("3.75"), "ondemand": Decimal("4.85"), "overage": Decimal("5.35")},
}

# 8 billing periods per contract -> 150 contracts * 8 = 1,200 draft invoices!
BILLING_PERIODS = [
    ("2026-04", "2026-04-01", "2026-04-30"),
    ("2026-05", "2026-05-01", "2026-05-31"),
    ("2026-06", "2026-06-01", "2026-06-30"),
    ("2026-07", "2026-07-01", "2026-07-31"),
    ("2026-08", "2026-08-01", "2026-08-31"),
    ("2026-09", "2026-09-01", "2026-09-30"),
    ("2026-10-P1", "2026-10-01", "2026-10-12"),
    ("2026-10-P2", "2026-10-13", "2026-10-25"),
]

DISCREPANCY_CATEGORIES = [
    "DUPLICATE_CHARGE",
    "INCORRECT_GPU_RATE",
    "MISSING_USAGE",
    "RESERVED_CAPACITY_ERROR",
    "OVERAGE_ERROR",
    "SLA_CREDIT_MISSING",
    "SLA_CREDIT_INCORRECT",
    "PREPAYMENT_MISMATCH",
    "EXPIRED_CONTRACT",
    "BILLING_PERIOD_MISMATCH",
    "CURRENCY_MISMATCH",
    "TAX_MISMATCH",
    "USAGE_MISMATCH",
]


def _fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse_date(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d")


def generate_customers(cfg: Agent5DatasetConfig, rng: random.Random) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    regions = ["US-EAST-01 (NJ)", "US-WEST-01 (NV)", "US-CENTRAL-01 (IL)", "EU-WEST-01 (UK)"]
    for i in range(1, cfg.target_customers + 1):
        prefix = COMPANY_PREFIXES[(i - 1) % len(COMPANY_PREFIXES)]
        suffix = COMPANY_SUFFIXES[((i - 1) // len(COMPANY_PREFIXES)) % len(COMPANY_SUFFIXES)]
        tier_tag = "" if i <= 24 * 10 else f" #{i}"
        seg = SEGMENTS[(i - 1) % len(SEGMENTS)]
        reg = regions[(i - 1) % len(regions)]
        currency = "EUR" if (reg.startswith("EU") and i % 10 == 0) else ("GBP" if (reg.startswith("EU") and i % 15 == 0) else "USD")
        bstatus = "DELINQUENT_HOLD" if i % 29 == 0 else "ACTIVE"
        rows.append(
            {
                "customer_id": f"CUST-{i:04d}",
                "customer_name": f"{prefix} {suffix}{tier_tag} ({i:02d})",
                "customer_segment": seg,
                "region": reg,
                "billing_currency": currency,
                "billing_status": bstatus,
            }
        )
    return pd.DataFrame(rows)


def generate_contracts_and_rate_cards(
    customers_df: pd.DataFrame,
    topo_df: pd.DataFrame,
    cfg: Agent5DatasetConfig,
    rng: random.Random,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    clusters = sorted(topo_df["cluster_id"].unique().tolist())
    gpu_models = ["H100_SXM5_80GB", "H200_SXM_141GB", "GB200_NVL72"]
    billing_models = ["Reserved_Capacity", "On_Demand", "Committed_Usage", "Hybrid_Usage"]
    sla_tiers = ["Platinum_Reserved", "Gold_Committed", "Standard_OnDemand"]
    cust_records = customers_df.to_dict(orient="records")

    contracts: list[dict[str, Any]] = []
    rate_cards: list[dict[str, Any]] = []
    rc_seq = 1

    for i in range(1, cfg.target_contracts + 1):
        cust = cust_records[(i - 1) % len(cust_records)]
        cluster_id = clusters[(i - 1) % len(clusters)]
        gpu_model = gpu_models[(i - 1) % len(gpu_models)]
        bmodel = billing_models[(i - 1) % len(billing_models)]
        sla_tier = (
            "Platinum_Reserved"
            if bmodel in ("Reserved_Capacity", "Hybrid_Usage") and i % 2 == 1
            else ("Gold_Committed" if bmodel == "Committed_Usage" else "Standard_OnDemand")
        )
        committed_gpus = (
            rng.choice([8, 16, 32])
            if gpu_model != "GB200_NVL72"
            else rng.choice([16, 36, 72])
        )
        if bmodel == "On_Demand":
            committed_gpus = 0

        # 12 contracts intentionally expired early (2026-09-30) to test EXPIRED_CONTRACT validation cleanly
        is_early_exp = i % 13 == 0
        start_date = "2026-04-01"
        end_date = "2026-09-30" if is_early_exp else "2027-03-31"
        c_status = "EXPIRED" if is_early_exp else "ACTIVE"

        base_rates = GPU_BASE_RATES[gpu_model]
        discount = Decimal("0.95") if cust["customer_segment"] == "Enterprise" else Decimal("1.00")
        res_rate = d2(base_rates["reserved"] * discount)
        ond_rate = d2(base_rates["ondemand"] * discount)
        ovr_rate = d2(base_rates["overage"] * discount)
        hourly_rate = res_rate if bmodel == "Reserved_Capacity" else ond_rate
        min_commit_hours = Decimal(committed_gpus * 120) if bmodel in ("Committed_Usage", "Hybrid_Usage") else Decimal("0.00")
        min_commit_amt = d2(min_commit_hours * res_rate)
        reserved_cap = committed_gpus if bmodel in ("Reserved_Capacity", "Hybrid_Usage") else 0

        cid = f"CTR-{i:04d}"
        contracts.append(
            {
                "contract_id": cid,
                "customer_id": cust["customer_id"],
                "contract_start_date": start_date,
                "contract_end_date": end_date,
                "contract_status": c_status,
                "committed_gpu_count": committed_gpus,
                "gpu_model": gpu_model,
                "cluster_id": cluster_id,
                "billing_model": bmodel,
                "contracted_hourly_rate": str(hourly_rate),
                "minimum_commitment": str(min_commit_amt),
                "overage_rate": str(ovr_rate),
                "reserved_capacity": reserved_cap,
                "billing_cycle": "MONTHLY" if i % 4 != 0 else "BIWEEKLY_OCT_SPLIT",
                "sla_tier": sla_tier,
                "payment_terms": "NET_30" if cust["customer_segment"] != "Startup" else "NET_15",
            }
        )

        # Historical rate revision on 1/3rd of contracts (effective 2026-04-01..2026-07-31 then 2026-08-01..2027-03-31)
        if i % 3 == 0:
            old_hourly = d2(hourly_rate + Decimal("0.15"))
            old_res = d2(res_rate + Decimal("0.10"))
            old_ond = d2(ond_rate + Decimal("0.15"))
            old_ovr = d2(ovr_rate + Decimal("0.20"))
            rate_cards.append(
                {
                    "rate_card_id": f"RC-{rc_seq:04d}",
                    "contract_id": cid,
                    "customer_id": cust["customer_id"],
                    "gpu_model": gpu_model,
                    "billing_model": bmodel,
                    "effective_start_date": "2026-04-01",
                    "effective_end_date": "2026-07-31",
                    "hourly_rate": str(old_hourly),
                    "currency": cust["billing_currency"],
                    "reserved_capacity_rate": str(old_res),
                    "on_demand_rate": str(old_ond),
                    "overage_rate": str(old_ovr),
                    "minimum_billable_hours": str(min_commit_hours),
                    "rounding_policy": "ROUND_HALF_UP_2DP",
                }
            )
            rc_seq += 1
            eff_start = "2026-08-01"
        else:
            eff_start = "2026-04-01"

        rate_cards.append(
            {
                "rate_card_id": f"RC-{rc_seq:04d}",
                "contract_id": cid,
                "customer_id": cust["customer_id"],
                "gpu_model": gpu_model,
                "billing_model": bmodel,
                "effective_start_date": eff_start,
                "effective_end_date": "2027-03-31",
                "hourly_rate": str(hourly_rate),
                "currency": cust["billing_currency"],
                "reserved_capacity_rate": str(res_rate),
                "on_demand_rate": str(ond_rate),
                "overage_rate": str(ovr_rate),
                "minimum_billable_hours": str(min_commit_hours),
                "rounding_policy": "ROUND_HALF_UP_2DP",
            }
        )
        rc_seq += 1

    return pd.DataFrame(contracts), pd.DataFrame(rate_cards)


def generate_usage_metering(
    *,
    contracts_df: pd.DataFrame,
    topo_df: pd.DataFrame,
    jobs_df: pd.DataFrame,
    cfg: Agent5DatasetConfig,
    rng: random.Random,
) -> pd.DataFrame:
    """Create 18,000 realistic GPU usage metering rows linked strictly to real nodes & jobs."""
    nodes_by_cluster: dict[str, list[dict[str, Any]]] = {}
    for t in topo_df.to_dict(orient="records"):
        nodes_by_cluster.setdefault(t["cluster_id"], []).append(t)

    jobs_by_cluster: dict[str, list[dict[str, Any]]] = {}
    for j in jobs_df.to_dict(orient="records"):
        jobs_by_cluster.setdefault(j["cluster_id"], []).append(j)

    contracts = contracts_df.to_dict(orient="records")
    usage_rows: list[dict[str, Any]] = []
    uid = 1

    # Generate 15 records per (contract, billing_period) = 150 * 8 * 15 = 18,000 rows!
    for c in contracts:
        cid = c["contract_id"]
        cust_id = c["customer_id"]
        cls_id = c["cluster_id"]
        gpu_model = c["gpu_model"]
        bmodel = c["billing_model"]
        committed_gpus = int(c["committed_gpu_count"])

        cls_nodes = nodes_by_cluster[cls_id]
        matching_nodes = [n for n in cls_nodes if n["gpu_model"] == gpu_model] or cls_nodes
        cls_jobs = jobs_by_cluster.get(cls_id, jobs_df.to_dict(orient="records")[:10])

        for p_idx, (period_id, p_start, p_end) in enumerate(BILLING_PERIODS):
            p_start_dt = _parse_date(p_start)
            p_end_dt = _parse_date(p_end)
            span_days = max(1, (p_end_dt - p_start_dt).days)

            for r_i in range(15):
                node = matching_nodes[r_i % len(matching_nodes)]
                gpu_num = (r_i + p_idx) % 8
                gpu_id = f"{node['node_id']}-gpu-{gpu_num}"
                job = cls_jobs[(r_i + p_idx) % len(cls_jobs)]
                active_job_id = str(job["job_id"])

                day_off = (r_i * 19 + p_idx * 3) % span_days
                start_dt = p_start_dt + timedelta(days=day_off, hours=(r_i * 5) % 16)
                dur_hrs = Decimal(str(rng.choice([4.0, 6.0, 8.0, 12.0, 16.0])))
                gpu_cnt = 1 if node["gpu_model"] != "GB200_NVL72" else rng.choice([1, 2, 4])
                alloc_hrs = d2(dur_hrs * Decimal(gpu_cnt))
                actual_hrs = alloc_hrs
                billable_hrs = alloc_hrs
                end_dt = start_dt + timedelta(hours=float(dur_hrs))
                meter_dt = end_dt + timedelta(minutes=rng.randint(2, 18))
                util_pct = round(rng.uniform(72.0, 98.5), 1)
                status = "VALIDATED_BILLABLE"

                # Deterministic scenario distribution per slot r_i inside each period
                if r_i == 1 and c["contract_status"] == "EXPIRED" and period_id.startswith("2026-10"):
                    status = "OUTSIDE_CONTRACT_DATES"
                    billable_hrs = Decimal("0.00")
                elif r_i == 2 and p_idx % 2 == 0:
                    # Duplicate metering: identical job/time interval emitted right after primary row 0!
                    prev = usage_rows[-1]
                    usage_rows.append(
                        {
                            "usage_record_id": f"USG-{uid:06d}",
                            "customer_id": cust_id,
                            "contract_id": cid,
                            "cluster_id": prev["cluster_id"],
                            "rack_id": prev["rack_id"],
                            "node_id": prev["node_id"],
                            "gpu_id": prev["gpu_id"],
                            "active_job_id": prev["active_job_id"],
                            "gpu_model": c["gpu_model"],
                            "usage_start_time": prev["usage_start_time"],
                            "usage_end_time": prev["usage_end_time"],
                            "allocated_gpu_hours": prev["allocated_gpu_hours"],
                            "actual_gpu_hours": prev["actual_gpu_hours"],
                            "billable_gpu_hours": "0.00",
                            "utilization_percentage": prev["utilization_percentage"],
                            "usage_status": "DUPLICATE_METERING",
                            "metering_source": "dcgm-usage-exporter",
                            "metering_timestamp": prev["metering_timestamp"],
                            "billing_period": period_id,
                        }
                    )
                    uid += 1
                    continue
                elif r_i == 3 and bmodel in ("Reserved_Capacity", "Hybrid_Usage"):
                    status = "IDLE_RESERVED"
                    active_job_id = "IDLE_NO_JOB"
                    actual_hrs = Decimal("0.00")
                    billable_hrs = alloc_hrs  # Reserved block still billable via reservation
                    util_pct = 0.0
                elif r_i == 4 and bmodel in ("Committed_Usage", "Hybrid_Usage"):
                    status = "OVER_COMMITTED_CAPACITY"
                    over_mul = Decimal(str(max(1, committed_gpus // 4)))
                    alloc_hrs = d2(dur_hrs * Decimal("2") + over_mul)
                    actual_hrs = alloc_hrs
                    billable_hrs = alloc_hrs
                elif r_i == 5 and p_idx % 2 == 1:
                    status = "MISSING_METERING"
                    meter_dt = end_dt + timedelta(hours=72)
                    # Actual compute happened, draft missed it
                    billable_hrs = actual_hrs
                elif r_i == 6 and p_idx % 3 == 0:
                    status = "DELAYED_METERING"
                    meter_dt = end_dt + timedelta(hours=30)
                elif r_i == 7 and p_idx % 3 == 1:
                    status = "CALCULATION_MISMATCH"
                    # Metered actual is lower than allocated idle padding; true billable = actual
                    actual_hrs = d2(alloc_hrs * Decimal("0.75"))
                    billable_hrs = actual_hrs
                elif r_i == 8 and p_idx % 4 == 0:
                    status = "OVERLAPPING_RECORDS"
                    start_dt = p_start_dt + timedelta(days=day_off, hours=2)
                    end_dt = start_dt + timedelta(hours=float(dur_hrs))
                    billable_hrs = d2(actual_hrs * Decimal("0.50"))
                elif r_i == 9 and p_idx % 3 == 2:
                    status = "FAILED_JOB_NON_BILLABLE"
                    actual_hrs = d2(alloc_hrs * Decimal("0.25"))
                    billable_hrs = Decimal("0.00")
                    util_pct = 12.4
                elif r_i == 10 and p_idx % 2 == 0:
                    status = "INTERRUPTED_JOB_PRORATED"
                    actual_hrs = d2(alloc_hrs * Decimal("0.60"))
                    billable_hrs = actual_hrs
                    util_pct = 68.0
                elif r_i == 11 and p_idx % 5 == 0:
                    status = "NON_BILLABLE_INTERNAL"
                    active_job_id = "IDLE_NO_JOB"
                    billable_hrs = Decimal("0.00")
                elif bmodel == "Reserved_Capacity":
                    status = "BILLABLE_RESERVED"

                usage_rows.append(
                    {
                        "usage_record_id": f"USG-{uid:06d}",
                        "customer_id": cust_id,
                        "contract_id": cid,
                        "cluster_id": node["cluster_id"],
                        "rack_id": node["rack_id"],
                        "node_id": node["node_id"],
                        "gpu_id": gpu_id,
                        "active_job_id": active_job_id,
                        "gpu_model": c["gpu_model"],
                        "usage_start_time": _fmt_ts(start_dt),
                        "usage_end_time": _fmt_ts(end_dt),
                        "allocated_gpu_hours": f"{alloc_hrs:.2f}",
                        "actual_gpu_hours": f"{actual_hrs:.2f}",
                        "billable_gpu_hours": f"{billable_hrs:.2f}",
                        "utilization_percentage": util_pct,
                        "usage_status": status,
                        "metering_source": rng.choice(["dcgm-usage-exporter", "slurm-acct", "cks-billing-collector"]),
                        "metering_timestamp": _fmt_ts(meter_dt),
                        "billing_period": period_id,
                    }
                )
                uid += 1

    return pd.DataFrame(usage_rows)


def _lookup_rate_card(rate_cards_by_contract: dict[str, list[dict[str, Any]]], contract_id: str, period_start: str) -> dict[str, Any]:
    cards = rate_cards_by_contract[contract_id]
    for rc in cards:
        if rc["effective_start_date"] <= period_start <= rc["effective_end_date"]:
            return rc
    return cards[-1]


def generate_financial_records(
    *,
    customers_df: pd.DataFrame,
    contracts_df: pd.DataFrame,
    rate_cards_df: pd.DataFrame,
    usage_df: pd.DataFrame,
    incidents_df: pd.DataFrame,
    jobs_df: pd.DataFrame,
    rng: random.Random,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Deterministically build SLA credits, prepayments, draft invoices, line items, and ground truth."""
    cust_by_id = {r["customer_id"]: r for r in customers_df.to_dict(orient="records")}
    rc_by_contract: dict[str, list[dict[str, Any]]] = {}
    for rc in rate_cards_df.to_dict(orient="records"):
        rc_by_contract.setdefault(rc["contract_id"], []).append(rc)

    # Index real resolved incidents by cluster for SLA credit generation
    inc_by_cluster: dict[str, list[dict[str, Any]]] = {}
    for inc in incidents_df.to_dict(orient="records"):
        inc_by_cluster.setdefault(inc["cluster_id"], []).append(inc)
    jobs_by_cluster: dict[str, list[dict[str, Any]]] = {}
    for j in jobs_df.to_dict(orient="records"):
        jobs_by_cluster.setdefault(j["cluster_id"], []).append(j)

    # Group usage by (contract_id, billing_period)
    usage_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for u in usage_df.to_dict(orient="records"):
        usage_groups.setdefault((u["contract_id"], u["billing_period"]), []).append(u)

    sla_credits: list[dict[str, Any]] = []
    prepay_txns: list[dict[str, Any]] = []
    draft_invoices: list[dict[str, Any]] = []
    line_items: list[dict[str, Any]] = []
    ground_truth: list[dict[str, Any]] = []

    inv_seq = 1
    li_seq = 1
    sla_seq = 1
    pp_seq = 1
    gt_seq = 1

    contracts = contracts_df.to_dict(orient="records")
    # Track cumulative prepayment balance per contract
    prepay_balance: dict[str, Decimal] = {}
    for idx_c, c in enumerate(contracts):
        cid = c["contract_id"]
        cust = cust_by_id[c["customer_id"]]
        # ~93% of contracts have active prepayment deposits (keeping total ledger transactions in 1,000-3,000 band)
        if idx_c % 15 != 14:
            deposit = d2(Decimal(rng.choice(["1500.00", "2500.00", "4000.00", "6500.00", "9000.00"])))
            prepay_txns.append(
                {
                    "transaction_id": f"PP-{pp_seq:05d}",
                    "customer_id": c["customer_id"],
                    "contract_id": cid,
                    "transaction_date": "2026-03-28 10:00:00",
                    "transaction_type": "DEPOSIT",
                    "transaction_amount": f"{deposit:.2f}",
                    "currency": cust["billing_currency"],
                    "opening_balance": "0.00",
                    "closing_balance": f"{deposit:.2f}",
                    "applied_invoice_id": "",
                    "transaction_reference": f"WIRE-DEP-{cid}",
                    "transaction_status": "POSTED",
                }
            )
            pp_seq += 1
            prepay_balance[cid] = deposit
        else:
            prepay_balance[cid] = Decimal("0.00")

    cat_cursor = 0
    for c_idx, c in enumerate(contracts):
        cid = c["contract_id"]
        cust_id = c["customer_id"]
        cust = cust_by_id[cust_id]
        currency = cust["billing_currency"]
        cls_id = c["cluster_id"]
        bmodel = c["billing_model"]
        sla_tier = c["sla_tier"]
        cls_incidents = inc_by_cluster.get(cls_id, incidents_df.to_dict(orient="records")[:20])
        cls_jobs = jobs_by_cluster.get(cls_id, jobs_df.to_dict(orient="records")[:10])

        for p_idx, (period_id, p_start, p_end) in enumerate(BILLING_PERIODS):
            inv_id = f"INV-{inv_seq:05d}"
            inv_seq += 1

            rc = _lookup_rate_card(rc_by_contract, cid, p_start)
            res_rate = Decimal(rc["reserved_capacity_rate"])
            ond_rate = Decimal(rc["on_demand_rate"])
            ovr_rate = Decimal(rc["overage_rate"])
            hourly_rate = Decimal(rc["hourly_rate"])

            u_list = usage_groups.get((cid, period_id), [])
            # Compute deterministic expected base usage, reserved, and overage charges
            active_billable_hrs = Decimal("0.00")
            reserved_hrs = Decimal("0.00")
            overage_hrs = Decimal("0.00")
            sample_usage_ref = u_list[0]["usage_record_id"] if u_list else ""

            for u in u_list:
                ustatus = u["usage_status"]
                bh = Decimal(u["billable_gpu_hours"])
                if ustatus == "IDLE_RESERVED" or ustatus == "BILLABLE_RESERVED":
                    reserved_hrs += bh
                elif ustatus == "OVER_COMMITTED_CAPACITY":
                    overage_hrs += bh
                elif ustatus not in ("DUPLICATE_METERING", "FAILED_JOB_NON_BILLABLE", "NON_BILLABLE_INTERNAL", "OUTSIDE_CONTRACT_DATES"):
                    active_billable_hrs += bh

            # For Hybrid/Committed, add monthly committed baseline capacity block if contract is active in period
            contract_expired_in_period = (c["contract_status"] == "EXPIRED" and period_id.startswith("2026-10"))
            if contract_expired_in_period:
                exp_usage_charge = Decimal("0.00")
                exp_reserved_charge = Decimal("0.00")
                exp_overage_charge = Decimal("0.00")
            else:
                rate_to_use = res_rate if bmodel == "Reserved_Capacity" else (hourly_rate if bmodel != "On_Demand" else ond_rate)
                exp_usage_charge = d2(active_billable_hrs * rate_to_use)
                exp_reserved_charge = d2(reserved_hrs * res_rate)
                exp_overage_charge = d2(overage_hrs * ovr_rate)

            # Generate SLA credit records for ~50% of invoices (600 rows across 1,200 invoices!)
            exp_sla_credit = Decimal("0.00")
            if (c_idx + p_idx) % 2 == 0 and len(sla_credits) < 650:
                inc = cls_incidents[(c_idx * 7 + p_idx) % len(cls_incidents)]
                job = cls_jobs[(c_idx + p_idx) % len(cls_jobs)]
                inc_start = datetime.strptime(inc["first_detected_at"], "%Y-%m-%d %H:%M:%S")
                downtime_min = int(inc["downtime_minutes"])
                inc_end = inc_start + timedelta(minutes=downtime_min)
                sla_thr = "99.9%" if sla_tier == "Platinum_Reserved" else "99.5%"
                thr_min = 43 if sla_tier == "Platinum_Reserved" else 180

                is_alert_only_non_qualifying = (
                    inc["customer_impact"] == "NO_JOB_IMPACT_FALSE_ALARM"
                    or downtime_min <= thr_min
                    or sla_seq % 4 == 0
                )
                subtotal_pre_credit = exp_usage_charge + exp_reserved_charge + exp_overage_charge
                if is_alert_only_non_qualifying:
                    credit_pct = Decimal("0.00")
                    eligible_amt = Decimal("0.00")
                    approved_amt = Decimal("0.00")
                    c_status = "REJECTED_ALERT_ONLY"
                else:
                    credit_pct = Decimal("10.00") if downtime_min < 120 else Decimal("25.00")
                    eligible_amt = d2(subtotal_pre_credit * (credit_pct / Decimal("100")))
                    approved_amt = eligible_amt
                    c_status = "APPROVED"
                    exp_sla_credit = approved_amt

                sla_credits.append(
                    {
                        "sla_credit_id": f"SLA-{sla_seq:04d}",
                        "customer_id": cust_id,
                        "contract_id": cid,
                        "incident_id": inc["incident_id"],
                        "cluster_id": cls_id,
                        "affected_job_id": job["job_id"],
                        "incident_start_time": _fmt_ts(inc_start),
                        "incident_end_time": _fmt_ts(inc_end),
                        "service_downtime_minutes": downtime_min,
                        "sla_threshold": sla_thr,
                        "credit_percentage": f"{credit_pct:.2f}",
                        "eligible_credit_amount": f"{eligible_amt:.2f}",
                        "approved_credit_amount": f"{approved_amt:.2f}",
                        "credit_status": c_status,
                        "linked_invoice_id": inv_id,
                    }
                )
                sla_seq += 1

            gross_subtotal = d2(exp_usage_charge + exp_reserved_charge + exp_overage_charge - exp_sla_credit)
            if gross_subtotal < Decimal("0.00"):
                gross_subtotal = Decimal("0.00")

            # Prepayment drawdown if balance available
            exp_prepay_adj = Decimal("0.00")
            cur_bal = prepay_balance.get(cid, Decimal("0.00"))
            if cur_bal > Decimal("0.00") and gross_subtotal > Decimal("0.00"):
                draw = d2(min(cur_bal, d2(gross_subtotal * Decimal("0.50"))))
                if draw > Decimal("0.00"):
                    new_bal = d2(cur_bal - draw)
                    prepay_txns.append(
                        {
                            "transaction_id": f"PP-{pp_seq:05d}",
                            "customer_id": cust_id,
                            "contract_id": cid,
                            "transaction_date": f"{p_end} 23:55:00",
                            "transaction_type": "DRAWDOWN",
                            "transaction_amount": f"{draw:.2f}",
                            "currency": currency,
                            "opening_balance": f"{cur_bal:.2f}",
                            "closing_balance": f"{new_bal:.2f}",
                            "applied_invoice_id": inv_id,
                            "transaction_reference": f"APPLY-{inv_id}",
                            "transaction_status": "POSTED",
                        }
                    )
                    pp_seq += 1
                    prepay_balance[cid] = new_bal
                    exp_prepay_adj = draw

            # Occasional refund or positive credit adjustment to keep ledger rich & mathematically exact
            if p_idx == 5 and c_idx % 8 == 0 and prepay_balance[cid] > Decimal("200.00"):
                cur_bal = prepay_balance[cid]
                adj = Decimal("150.00")
                new_bal = d2(cur_bal + adj)
                prepay_txns.append(
                    {
                        "transaction_id": f"PP-{pp_seq:05d}",
                        "customer_id": cust_id,
                        "contract_id": cid,
                        "transaction_date": f"{p_end} 23:59:00",
                        "transaction_type": "ADJUSTMENT",
                        "transaction_amount": f"{adj:.2f}",
                        "currency": currency,
                        "opening_balance": f"{cur_bal:.2f}",
                        "closing_balance": f"{new_bal:.2f}",
                        "applied_invoice_id": "",
                        "transaction_reference": f"TRUEUP-{cid}-{period_id}",
                        "transaction_status": "POSTED",
                    }
                )
                pp_seq += 1
                prepay_balance[cid] = new_bal

            taxable_net = d2(max(Decimal("0.00"), gross_subtotal - exp_prepay_adj))
            exp_tax = d2(taxable_net * Decimal("0.08"))
            exp_total = d2(taxable_net + exp_tax)

            # Decide whether this draft invoice is clean (~68%) or has an intentional discrepancy (~32%)
            is_buggy = (inv_seq % 3 == 0) or contract_expired_in_period
            d_usage = exp_usage_charge
            d_reserved = exp_reserved_charge
            d_overage = exp_overage_charge
            d_sla = exp_sla_credit
            d_prepay = exp_prepay_adj
            d_tax = exp_tax
            d_currency = currency
            d_period_start = p_start
            d_period_end = p_end
            d_extra_dup_charge = Decimal("0.00")

            if not is_buggy:
                exp_status = "VALIDATED"
                disc_cat = "NONE_VALIDATED"
                root_cause = "All metered GPU hours, contract rates, SLA credits, prepayments, and taxes reconcile cleanly."
                req_fin = "NO"
            else:
                if contract_expired_in_period:
                    disc_cat = "EXPIRED_CONTRACT"
                    d_usage = d2(sum(Decimal(u["actual_gpu_hours"]) for u in u_list) * hourly_rate) or Decimal("240.00")
                    root_cause = f"Draft billed {d_usage} after contract {cid} expired on {c['contract_end_date']}."
                else:
                    disc_cat = DISCREPANCY_CATEGORIES[cat_cursor % (len(DISCREPANCY_CATEGORIES) - 1)]
                    # Avoid picking SLA_CREDIT_* if no SLA record exists -> pick another clean fault!
                    if disc_cat == "SLA_CREDIT_MISSING" and exp_sla_credit == Decimal("0.00"):
                        disc_cat = "DUPLICATE_CHARGE"
                    elif disc_cat == "SLA_CREDIT_INCORRECT" and exp_sla_credit == Decimal("0.00"):
                        disc_cat = "INCORRECT_GPU_RATE"
                    elif disc_cat == "PREPAYMENT_MISMATCH" and exp_prepay_adj == Decimal("0.00"):
                        disc_cat = "TAX_MISMATCH"
                    elif disc_cat == "RESERVED_CAPACITY_ERROR" and exp_reserved_charge == Decimal("0.00"):
                        disc_cat = "OVERAGE_ERROR" if exp_overage_charge > Decimal("0.00") else "INCORRECT_GPU_RATE"
                    cat_cursor += 1

                    if disc_cat == "DUPLICATE_CHARGE":
                        d_extra_dup_charge = d2(Decimal("12.00") * hourly_rate)
                        d_usage = d2(d_usage + d_extra_dup_charge)
                        root_cause = f"Duplicate line item added (+{d_extra_dup_charge}) on {sample_usage_ref}."
                    elif disc_cat == "INCORRECT_GPU_RATE":
                        delta = d2(active_billable_hrs * Decimal("0.40")) if active_billable_hrs > 0 else Decimal("48.00")
                        d_usage = d2(d_usage + delta)
                        root_cause = f"Billed wrong rate card tier (+${delta}) instead of contract {cid} effective rate {hourly_rate}."
                    elif disc_cat == "MISSING_USAGE":
                        drop = d2(min(d_usage, Decimal("35.00")))
                        d_usage = d2(d_usage - drop)
                        root_cause = f"Omitted metered usage hours worth {drop} (potential revenue leakage)."
                    elif disc_cat == "RESERVED_CAPACITY_ERROR":
                        d_reserved = d2(d_reserved + Decimal("95.00"))
                        root_cause = f"Reserved capacity block double-billed beyond committed_gpu_count={c['committed_gpu_count']}."
                    elif disc_cat == "OVERAGE_ERROR":
                        d_overage = d2(max(Decimal("0.00"), d_overage - Decimal("42.50"))) if d_overage > Decimal("50.00") else d2(d_overage + Decimal("55.00"))
                        root_cause = "Applied incorrect on-demand rate to overage GPU hours instead of contract overage_rate."
                    elif disc_cat == "SLA_CREDIT_MISSING":
                        d_sla = Decimal("0.00")
                        root_cause = f"Approved SLA credit (${exp_sla_credit}) was omitted from draft invoice."
                    elif disc_cat == "SLA_CREDIT_INCORRECT":
                        d_sla = d2(exp_sla_credit + Decimal("65.00"))
                        root_cause = f"Draft applied excessive SLA credit (${d_sla} vs approved ${exp_sla_credit})."
                    elif disc_cat == "PREPAYMENT_MISMATCH":
                        d_prepay = d2(max(Decimal("0.00"), exp_prepay_adj - Decimal("80.00")))
                        root_cause = f"Prepayment drawdown applied (${d_prepay}) does not match ledger drawdown (${exp_prepay_adj})."
                    elif disc_cat == "BILLING_PERIOD_MISMATCH":
                        d_period_start = "2026-03-29"
                        d_usage = d2(d_usage + Decimal("30.00"))
                        root_cause = f"Draft billing window {d_period_start}..{d_period_end} includes out-of-period usage."
                    elif disc_cat == "CURRENCY_MISMATCH":
                        d_currency = "EUR" if currency == "USD" else "USD"
                        root_cause = f"Draft billed in {d_currency} instead of customer contract currency {currency}."
                    elif disc_cat == "TAX_MISMATCH":
                        d_tax = d2(taxable_net * Decimal("0.14"))
                        root_cause = f"Applied incorrect 14% tax (${d_tax}) instead of standard 8% rate (${exp_tax})."
                    else:
                        disc_cat = "USAGE_MISMATCH"
                        d_usage = d2(d_usage + Decimal("27.50"))
                        root_cause = "Allocated hours billed instead of verified actual billable GPU hours."

                d_net_for_tax = d2(max(Decimal("0.00"), d_usage + d_reserved + d_overage - d_sla - d_prepay))
                if disc_cat != "TAX_MISMATCH":
                    d_tax = d2(d_net_for_tax * Decimal("0.08"))
                d_total = d2(d_net_for_tax + d_tax)

                if disc_cat == "CURRENCY_MISMATCH":
                    # Even if numerical amounts match before FX conversion, currency differs!
                    exp_status = "EXCEPTION"
                elif disc_cat in ("BILLING_PERIOD_MISMATCH", "USAGE_MISMATCH") and abs(d_total - exp_total) <= Decimal("35.00"):
                    exp_status = "REVIEW_REQUIRED"
                else:
                    exp_status = "EXCEPTION"
                req_fin = "YES"

            if not is_buggy:
                d_total = exp_total

            inv_date_dt = _parse_date(p_end) + timedelta(days=2)
            due_date_dt = inv_date_dt + timedelta(days=30 if c["payment_terms"] == "NET_30" else 15)

            draft_invoices.append(
                {
                    "invoice_id": inv_id,
                    "customer_id": cust_id,
                    "contract_id": cid,
                    "billing_period_start": d_period_start,
                    "billing_period_end": d_period_end,
                    "invoice_date": inv_date_dt.strftime("%Y-%m-%d"),
                    "due_date": due_date_dt.strftime("%Y-%m-%d"),
                    "invoice_status": "DRAFT_PENDING_VALIDATION",
                    "total_gpu_usage_charges": f"{d_usage:.2f}",
                    "total_reserved_capacity_charges": f"{d_reserved:.2f}",
                    "total_overage_charges": f"{d_overage:.2f}",
                    "total_sla_credits": f"{d_sla:.2f}",
                    "total_prepaid_adjustments": f"{d_prepay:.2f}",
                    "tax_amount": f"{d_tax:.2f}",
                    "invoice_total": f"{d_total:.2f}",
                    "currency": d_currency,
                }
            )

            # Build itemized invoice line items that reconcile 100% with the draft invoice totals!
            eff_usage_qty = active_billable_hrs if active_billable_hrs > 0 else Decimal("1.00")
            eff_usage_rate = d2(d_usage / eff_usage_qty) if eff_usage_qty > 0 else d_usage
            line_items.append(
                {
                    "invoice_line_id": f"IL-{li_seq:06d}",
                    "invoice_id": inv_id,
                    "customer_id": cust_id,
                    "contract_id": cid,
                    "gpu_model": c["gpu_model"],
                    "charge_type": "GPU_USAGE",
                    "usage_record_reference": sample_usage_ref,
                    "quantity": f"{eff_usage_qty:.2f}",
                    "unit": "GPU_HOURS",
                    "unit_rate": f"{d2(d_usage / eff_usage_qty) if d_usage > 0 else Decimal('0.00'):.2f}",
                    "line_amount": f"{d_usage:.2f}",
                    "billing_period": period_id,
                    "description": f"{c['gpu_model']} compute usage ({period_id})",
                }
            )
            li_seq += 1

            line_items.append(
                {
                    "invoice_line_id": f"IL-{li_seq:06d}",
                    "invoice_id": inv_id,
                    "customer_id": cust_id,
                    "contract_id": cid,
                    "gpu_model": c["gpu_model"],
                    "charge_type": "RESERVED_CAPACITY",
                    "usage_record_reference": sample_usage_ref,
                    "quantity": f"{reserved_hrs:.2f}",
                    "unit": "RESERVED_GPU_HOURS",
                    "unit_rate": f"{res_rate:.2f}",
                    "line_amount": f"{d_reserved:.2f}",
                    "billing_period": period_id,
                    "description": f"Reserved {c['gpu_model']} capacity commitment ({period_id})",
                }
            )
            li_seq += 1

            line_items.append(
                {
                    "invoice_line_id": f"IL-{li_seq:06d}",
                    "invoice_id": inv_id,
                    "customer_id": cust_id,
                    "contract_id": cid,
                    "gpu_model": c["gpu_model"],
                    "charge_type": "OVERAGE",
                    "usage_record_reference": sample_usage_ref,
                    "quantity": f"{overage_hrs:.2f}",
                    "unit": "OVERAGE_GPU_HOURS",
                    "unit_rate": f"{ovr_rate:.2f}",
                    "line_amount": f"{d_overage:.2f}",
                    "billing_period": period_id,
                    "description": f"Burst usage above committed GPU quota ({period_id})",
                }
            )
            li_seq += 1

            line_items.append(
                {
                    "invoice_line_id": f"IL-{li_seq:06d}",
                    "invoice_id": inv_id,
                    "customer_id": cust_id,
                    "contract_id": cid,
                    "gpu_model": c["gpu_model"],
                    "charge_type": "SLA_CREDIT",
                    "usage_record_reference": "",
                    "quantity": "1.00",
                    "unit": "CREDIT",
                    "unit_rate": f"{(-d_sla):.2f}",
                    "line_amount": f"{(-d_sla):.2f}",
                    "billing_period": period_id,
                    "description": f"SLA incident credit deduction ({period_id})",
                }
            )
            li_seq += 1

            line_items.append(
                {
                    "invoice_line_id": f"IL-{li_seq:06d}",
                    "invoice_id": inv_id,
                    "customer_id": cust_id,
                    "contract_id": cid,
                    "gpu_model": c["gpu_model"],
                    "charge_type": "PREPAYMENT_ADJUSTMENT",
                    "usage_record_reference": "",
                    "quantity": "1.00",
                    "unit": "PREPAID_OFFSET",
                    "unit_rate": f"{(-d_prepay):.2f}",
                    "line_amount": f"{(-d_prepay):.2f}",
                    "billing_period": period_id,
                    "description": f"Prepayment drawdown applied ({period_id})",
                }
            )
            li_seq += 1

            line_items.append(
                {
                    "invoice_line_id": f"IL-{li_seq:06d}",
                    "invoice_id": inv_id,
                    "customer_id": cust_id,
                    "contract_id": cid,
                    "gpu_model": c["gpu_model"],
                    "charge_type": "TAX",
                    "usage_record_reference": "",
                    "quantity": "1.00",
                    "unit": "TAX",
                    "unit_rate": f"{d_tax:.2f}",
                    "line_amount": f"{d_tax:.2f}",
                    "billing_period": period_id,
                    "description": f"Applicable compute sales/VAT tax ({period_id})",
                }
            )
            li_seq += 1

            disc_amt = d2(d_total - exp_total)
            disc_pct = d2((disc_amt / exp_total * Decimal("100")) if exp_total > Decimal("0.00") else Decimal("0.00"))
            ground_truth.append(
                {
                    "validation_case_id": f"GT-{gt_seq:05d}",
                    "invoice_id": inv_id,
                    "customer_id": cust_id,
                    "contract_id": cid,
                    "expected_invoice_amount": f"{exp_total:.2f}",
                    "draft_invoice_amount": f"{d_total:.2f}",
                    "discrepancy_amount": f"{disc_amt:.2f}",
                    "discrepancy_percentage": f"{disc_pct:.2f}",
                    "expected_status": exp_status,
                    "discrepancy_category": disc_cat,
                    "root_cause": root_cause,
                    "requires_finance_approval": req_fin,
                }
            )
            gt_seq += 1

    return (
        pd.DataFrame(sla_credits),
        pd.DataFrame(prepay_txns),
        pd.DataFrame(draft_invoices),
        pd.DataFrame(line_items),
        pd.DataFrame(ground_truth),
    )


def run_generation(cfg: Agent5DatasetConfig) -> dict[str, int]:
    rng = random.Random(cfg.seed)
    topo_df = pd.read_csv(cfg.output_dir / "coreweave_topology_firmware_baselines.csv")
    jobs_df = pd.read_csv(cfg.output_dir / "coreweave_active_job_schedules.csv")
    incidents_df = pd.read_csv(cfg.output_dir / "coreweave_incident_history.csv")

    customers_df = generate_customers(cfg, rng)
    contracts_df, rate_cards_df = generate_contracts_and_rate_cards(customers_df, topo_df, cfg, rng)
    usage_df = generate_usage_metering(
        contracts_df=contracts_df,
        topo_df=topo_df,
        jobs_df=jobs_df,
        cfg=cfg,
        rng=rng,
    )
    sla_df, prepay_df, inv_df, lines_df, gt_df = generate_financial_records(
        customers_df=customers_df,
        contracts_df=contracts_df,
        rate_cards_df=rate_cards_df,
        usage_df=usage_df,
        incidents_df=incidents_df,
        jobs_df=jobs_df,
        rng=rng,
    )

    customers_df.to_csv(cfg.output_dir / "coreweave_customer_master.csv", index=False)
    contracts_df.to_csv(cfg.output_dir / "coreweave_customer_contracts.csv", index=False)
    rate_cards_df.to_csv(cfg.output_dir / "coreweave_contract_rate_cards.csv", index=False)
    usage_df.to_csv(cfg.output_dir / "coreweave_gpu_usage_metering.csv", index=False)
    sla_df.to_csv(cfg.output_dir / "coreweave_sla_credit_records.csv", index=False)
    prepay_df.to_csv(cfg.output_dir / "coreweave_prepayment_ledger.csv", index=False)
    inv_df.to_csv(cfg.output_dir / "coreweave_draft_invoices.csv", index=False)
    lines_df.to_csv(cfg.output_dir / "coreweave_invoice_line_items.csv", index=False)
    gt_df.to_csv(cfg.output_dir / "coreweave_billing_validation_ground_truth.csv", index=False)

    return {
        "coreweave_customer_master.csv": len(customers_df),
        "coreweave_customer_contracts.csv": len(contracts_df),
        "coreweave_contract_rate_cards.csv": len(rate_cards_df),
        "coreweave_gpu_usage_metering.csv": len(usage_df),
        "coreweave_sla_credit_records.csv": len(sla_df),
        "coreweave_prepayment_ledger.csv": len(prepay_df),
        "coreweave_draft_invoices.csv": len(inv_df),
        "coreweave_invoice_line_items.csv": len(lines_df),
        "coreweave_billing_validation_ground_truth.csv": len(gt_df),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Agent 5 Usage Billing synthetic datasets.")
    parser.add_argument("--seed", type=int, default=Agent5DatasetConfig.seed)
    parser.add_argument("--customers", type=int, default=Agent5DatasetConfig.target_customers)
    parser.add_argument("--contracts", type=int, default=Agent5DatasetConfig.target_contracts)
    args = parser.parse_args()

    cfg = Agent5DatasetConfig(
        seed=args.seed,
        target_customers=args.customers,
        target_contracts=args.contracts,
    )
    counts = run_generation(cfg)
    print("Generated Agent 5 datasets (seed=%d):" % cfg.seed)
    for name, cnt in counts.items():
        print(f"  - {name}: {cnt:,} rows")


if __name__ == "__main__":
    main()
