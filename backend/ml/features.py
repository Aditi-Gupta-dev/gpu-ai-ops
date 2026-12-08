"""Leak-free temporal feature engineering for Agent 1 (Node Failure Predictor)."""

from __future__ import annotations

import numpy as np
import pandas as pd

CRITICAL_XIDS = {48, 64, 74, 79, 95}
BENIGN_XIDS = {63, 94}

GPU_MODEL_MAP = {
    "H100_SXM5_80GB": 0,
    "H200_SXM_141GB": 1,
    "GB200_NVL72": 2,
}

FEATURE_COLUMNS = [
    "gpu_model_code",
    "gpu_count",
    "part_age_days",
    "is_infant_age",
    "is_lemon_batch",
    "prior_repair_count",
    "has_active_job",
    "node_uptime_hours",
    "gpu_temp_c",
    "gpu_power_w",
    "gpu_utilization_pct",
    "xid_error_code",
    "is_critical_xid",
    "is_benign_xid",
    "sram_dbe_count",
    "hbm_remapped_rows",
    "row_remap_pending_bin",
    "pcie_replay_per_min",
    "pcie_degraded_width",
    "nvlink_crc_flit_errors",
    "nvlink_active_links",
    "ib_port_rate_gbps",
    "ib_symbol_errors_15m",
    # Causal rolling per-GPU velocity and drift features (window <= current timestamp)
    "hbm_remap_delta_1",
    "hbm_remap_vel_24h",
    "hbm_remap_roll_mean_24h",
    "pcie_replay_delta_1",
    "pcie_replay_roll_mean_24h",
    "pcie_replay_roll_max_24h",
    "nvlink_crc_delta_1",
    "nvlink_crc_roll_mean_24h",
    "ib_symbol_delta_1",
    "ib_symbol_roll_mean_24h",
    "sram_dbe_roll_sum_24h",
    "gpu_temp_drift_24h",
    "gpu_power_drift_24h",
    "gpu_temp_roll_mean_24h",
    "gpu_power_roll_mean_24h",
    "composite_error_velocity",
    # Causal prior fix / verification history features (strictly captured before current event)
    "prior_verified_fault_fixes",
    "prior_false_positive_clears",
]


def engineer_node_failure_features(df: pd.DataFrame) -> pd.DataFrame:
    """Compute strictly causal per-GPU rolling features sorted by timestamp_utc.

    Never uses target labels, post-fault metadata, or future rows.
    """
    work = df.sort_values(["gpu_id", "timestamp_utc"]).copy()

    work["gpu_model_code"] = work["gpu_model"].map(GPU_MODEL_MAP).fillna(-1).astype(int)
    work["is_infant_age"] = (work["part_age_days"] < 65).astype(int)
    work["is_lemon_batch"] = (
        work["manufacturing_batch_id"].astype(str).str.contains("LEMON", case=False, na=False)
    ).astype(int)
    work["has_active_job"] = (work["active_job_id"] != "IDLE_NO_JOB").astype(int)
    work["is_critical_xid"] = work["xid_error_code"].isin(CRITICAL_XIDS).astype(int)
    work["is_benign_xid"] = work["xid_error_code"].isin(BENIGN_XIDS).astype(int)
    work["row_remap_pending_bin"] = (work["row_remap_pending_flag"] == "YES").astype(int)
    work["pcie_degraded_width"] = (work["pcie_link_gen_width"] != "Gen5_x16").astype(int)

    grp = work.groupby("gpu_id", sort=False)

    # 1-step (6h) differences per GPU
    work["hbm_remap_delta_1"] = grp["hbm_remapped_rows"].diff().fillna(0.0)
    work["pcie_replay_delta_1"] = grp["pcie_replay_per_min"].diff().fillna(0.0)
    work["nvlink_crc_delta_1"] = grp["nvlink_crc_flit_errors"].diff().fillna(0.0)
    work["ib_symbol_delta_1"] = grp["ib_symbol_errors_15m"].diff().fillna(0.0)

    # 24h (4 x 6h ticks) causal rolling stats
    work["hbm_remap_vel_24h"] = (
        grp["hbm_remapped_rows"].diff(periods=3).fillna(work["hbm_remap_delta_1"]) / 3.0
    )
    work["hbm_remap_roll_mean_24h"] = (
        grp["hbm_remapped_rows"].rolling(4, min_periods=1).mean().reset_index(level=0, drop=True)
    )
    work["pcie_replay_roll_mean_24h"] = (
        grp["pcie_replay_per_min"].rolling(4, min_periods=1).mean().reset_index(level=0, drop=True)
    )
    work["pcie_replay_roll_max_24h"] = (
        grp["pcie_replay_per_min"].rolling(4, min_periods=1).max().reset_index(level=0, drop=True)
    )
    work["nvlink_crc_roll_mean_24h"] = (
        grp["nvlink_crc_flit_errors"].rolling(4, min_periods=1).mean().reset_index(level=0, drop=True)
    )
    work["ib_symbol_roll_mean_24h"] = (
        grp["ib_symbol_errors_15m"].rolling(4, min_periods=1).mean().reset_index(level=0, drop=True)
    )
    work["sram_dbe_roll_sum_24h"] = (
        grp["sram_dbe_count"].rolling(4, min_periods=1).sum().reset_index(level=0, drop=True)
    )

    work["gpu_temp_roll_mean_24h"] = (
        grp["gpu_temp_c"].rolling(4, min_periods=1).mean().reset_index(level=0, drop=True)
    )
    work["gpu_power_roll_mean_24h"] = (
        grp["gpu_power_w"].rolling(4, min_periods=1).mean().reset_index(level=0, drop=True)
    )
    work["gpu_temp_drift_24h"] = work["gpu_temp_c"] - work["gpu_temp_roll_mean_24h"]
    work["gpu_power_drift_24h"] = work["gpu_power_w"] - work["gpu_power_roll_mean_24h"]

    work["composite_error_velocity"] = (
        np.maximum(0.0, work["hbm_remap_delta_1"]) / 50.0
        + np.maximum(0.0, work["pcie_replay_delta_1"]) / 2.0
        + np.maximum(0.0, work["nvlink_crc_delta_1"]) / 10.0
        + np.maximum(0.0, work["ib_symbol_delta_1"]) / 20.0
    )

    if "prior_verified_fault_fixes" in work.columns:
        work["prior_verified_fault_fixes"] = (
            pd.to_numeric(work["prior_verified_fault_fixes"], errors="coerce").fillna(0).astype(int)
        )
    else:
        work["prior_verified_fault_fixes"] = 0

    if "prior_false_positive_clears" in work.columns:
        work["prior_false_positive_clears"] = (
            pd.to_numeric(work["prior_false_positive_clears"], errors="coerce").fillna(0).astype(int)
        )
    else:
        work["prior_false_positive_clears"] = 0

    # Restore original index alignment
    return work.sort_index()
