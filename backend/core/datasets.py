"""Dataset loader and chronological telemetry index for CoreWeave CSV datasets."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from backend.core.config import get_settings


class DatasetRepository:
    """Loads and indexes the 6 CoreWeave CSV datasets using exact discovered columns."""

    def __init__(self, dataset_dir: Path | None = None) -> None:
        self.dataset_dir = dataset_dir or get_settings().dataset_dir
        self.node_failure_df = self._load_csv(
            "coreweave_node_failure_agent_5000.csv",
            sort_cols=["timestamp_utc", "node_id"],
        )
        self.power_thermal_df = self._load_csv(
            "coreweave_power_thermal_agent_5000.csv",
            sort_cols=["timestamp_utc", "rack_id"],
        )
        self.test_orchestration_df = self._load_csv(
            "coreweave_test_orchestration_agent_5000.csv",
            sort_cols=["timestamp_utc", "run_id"],
        )
        self.active_jobs_df = self._load_csv(
            "coreweave_active_job_schedules.csv",
            sort_cols=["start_time_utc", "job_id"],
        )
        self.topology_df = self._load_csv(
            "coreweave_topology_firmware_baselines.csv",
            sort_cols=["node_id"],
        )
        self.data_dictionary_df = self._load_csv("coreweave_agent_data_dictionary_v2.csv")

        # Agent 4 & Agent 5 datasets
        self.alert_events_df = self._load_csv_optional(
            "coreweave_alert_events.csv", sort_cols=["timestamp", "alert_id"]
        )
        self.incident_history_df = self._load_csv_optional(
            "coreweave_incident_history.csv", sort_cols=["first_detected_at", "incident_id"]
        )
        self.runbooks_df = self._load_csv_optional("coreweave_runbooks.csv")
        self.resource_ownership_df = self._load_csv_optional("coreweave_resource_ownership.csv")
        self.maintenance_windows_df = self._load_csv_optional(
            "coreweave_maintenance_windows.csv", sort_cols=["start_time", "maintenance_window_id"]
        )
        self.repair_tickets_df = self._load_csv_optional(
            "coreweave_repair_ticket_history.csv", sort_cols=["ticket_created_at", "ticket_id"]
        )
        self.customers_df = self._load_csv_optional("coreweave_customer_master.csv")
        self.contracts_df = self._load_csv_optional("coreweave_customer_contracts.csv")
        self.rate_cards_df = self._load_csv_optional("coreweave_contract_rate_cards.csv")
        self.usage_metering_df = self._load_csv_optional(
            "coreweave_gpu_usage_metering.csv", sort_cols=["usage_start_time", "usage_record_id"]
        )
        self.sla_credits_df = self._load_csv_optional("coreweave_sla_credit_records.csv")
        self.prepayment_ledger_df = self._load_csv_optional(
            "coreweave_prepayment_ledger.csv", sort_cols=["transaction_date", "transaction_id"]
        )
        self.draft_invoices_df = self._load_csv_optional("coreweave_draft_invoices.csv")
        self.invoice_line_items_df = self._load_csv_optional("coreweave_invoice_line_items.csv")
        self.billing_ground_truth_df = self._load_csv_optional("coreweave_billing_validation_ground_truth.csv")
        self.closed_loop_triage_df = self._load_csv_optional("coreweave_closed_loop_triage_seed.csv")
        self.triage_audit_history_df = self._load_csv_optional("coreweave_triage_audit_history.csv")
        self.ml_feedback_samples_df = self._load_csv_optional("coreweave_ml_feedback_samples.csv")

        # Chronological ticks (100 distinct 6-hour windows in Node Failure)
        self.nf_timestamps: list[str] = sorted(
            self.node_failure_df["timestamp_utc"].unique().tolist()
        )
        self.pt_timestamps: list[str] = sorted(
            self.power_thermal_df["timestamp_utc"].unique().tolist()
        )
        self.max_ticks: int = len(self.nf_timestamps)

        self.nf_by_ts: dict[str, pd.DataFrame] = {
            ts: grp.reset_index(drop=True)
            for ts, grp in self.node_failure_df.groupby("timestamp_utc", sort=False)
        }
        self.pt_by_ts: dict[str, pd.DataFrame] = {
            ts: grp.reset_index(drop=True)
            for ts, grp in self.power_thermal_df.groupby("timestamp_utc", sort=False)
        }

        self.topology_by_node: dict[str, dict[str, Any]] = {
            row["node_id"]: row
            for row in self.topology_df.to_dict(orient="records")
        }
        self.jobs_by_id: dict[str, dict[str, Any]] = {
            row["job_id"]: row
            for row in self.active_jobs_df.to_dict(orient="records")
        }
        self.jobs_by_node: dict[str, list[dict[str, Any]]] = {}
        for row in self.active_jobs_df.to_dict(orient="records"):
            self.jobs_by_node.setdefault(row["node_id"], []).append(row)

        self.hourly_rate_by_gpu_model: dict[str, float] = {
            "H100_SXM5_80GB": 2.44,
            "H200_SXM_141GB": 3.31,
            "GB200_NVL72": 4.62,
        }
        if not self.rate_cards_df.empty and "gpu_model" in self.rate_cards_df.columns:
            try:
                rates = self.rate_cards_df.copy()
                rates["hourly_rate_num"] = pd.to_numeric(rates["hourly_rate"], errors="coerce")
                grouped = rates.groupby("gpu_model")["hourly_rate_num"].mean().dropna()
                for gpu_m, val in grouped.items():
                    self.hourly_rate_by_gpu_model[str(gpu_m)] = round(float(val), 4)
            except Exception:
                pass

    def _load_csv(self, filename: str, sort_cols: list[str] | None = None) -> pd.DataFrame:
        path = self.dataset_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"Required dataset file not found: {path}")
        df = pd.read_csv(path)
        if sort_cols:
            df = df.sort_values(sort_cols).reset_index(drop=True)
        return df

    def _load_csv_optional(self, filename: str, sort_cols: list[str] | None = None) -> pd.DataFrame:
        path = self.dataset_dir / filename
        if not path.exists():
            return pd.DataFrame()
        df = pd.read_csv(path, keep_default_na=False)
        if sort_cols and all(c in df.columns for c in sort_cols):
            df = df.sort_values(sort_cols).reset_index(drop=True)
        return df

    def get_nf_slice(self, tick: int) -> tuple[str, pd.DataFrame]:
        """Return (timestamp_utc, DataFrame of 50 node telemetry rows) for a replay tick."""
        idx = tick % len(self.nf_timestamps)
        ts = self.nf_timestamps[idx]
        return ts, self.nf_by_ts[ts]

    def get_nf_history_up_to(self, tick: int) -> pd.DataFrame:
        """Return all NF rows up to the given tick timestamp (zero future leakage)."""
        idx = tick % len(self.nf_timestamps)
        ts = self.nf_timestamps[idx]
        return self.node_failure_df[self.node_failure_df["timestamp_utc"] <= ts].copy()

    def get_pt_slice(self, tick: int) -> tuple[str, pd.DataFrame]:
        """Return (timestamp_utc, DataFrame of 25 rack telemetry rows) for a replay tick."""
        idx = tick % len(self.pt_timestamps)
        ts = self.pt_timestamps[idx]
        return ts, self.pt_by_ts[ts]

    def get_to_slice(self, tick: int, batch_size: int = 50) -> pd.DataFrame:
        """Return a chronological slice of Test Orchestration runs for a replay tick."""
        total = len(self.test_orchestration_df)
        n_batches = max(1, total // batch_size)
        b_idx = tick % n_batches
        start = b_idx * batch_size
        end = min(total, start + batch_size)
        return self.test_orchestration_df.iloc[start:end].reset_index(drop=True)

    def get_alert_events_slice(self, tick: int, batch_size: int = 24) -> pd.DataFrame:
        """Return a chronological slice of infrastructure alert events for a replay tick."""
        if self.alert_events_df.empty:
            return pd.DataFrame()
        total = len(self.alert_events_df)
        n_batches = max(1, total // batch_size)
        b_idx = tick % n_batches
        start = b_idx * batch_size
        end = min(total, start + batch_size)
        return self.alert_events_df.iloc[start:end].reset_index(drop=True)


@lru_cache
def get_dataset_repo() -> DatasetRepository:
    """Cached singleton DatasetRepository."""
    return DatasetRepository()
