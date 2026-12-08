"""Time-based ML training, backtesting, and model persistence for Agent 1."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from xgboost import XGBClassifier

from backend.core.config import get_settings
from backend.core.datasets import DatasetRepository, get_dataset_repo
from backend.core.schemas import MLBacktestMetricsResponse
from backend.ml.features import FEATURE_COLUMNS, engineer_node_failure_features

logger = logging.getLogger(__name__)

BUNDLE_FILENAME = "node_failure_models.joblib"
METRICS_FILENAME = "backtest_metrics.json"


class ModelEnsembleWrapper:
    """Blends LightGBM and XGBoost probabilities cleanly for inference."""

    def __init__(self, lgbm_model: LGBMClassifier, xgb_model: XGBClassifier, lgb_weight: float = 0.5) -> None:
        self.lgbm_model = lgbm_model
        self.xgb_model = xgb_model
        self.lgb_weight = lgb_weight

    def predict_proba_positive(self, X: pd.DataFrame) -> np.ndarray:
        p_lgb = self.lgbm_model.predict_proba(X)[:, 1]
        p_xgb = self.xgb_model.predict_proba(X)[:, 1]
        return self.lgb_weight * p_lgb + (1.0 - self.lgb_weight) * p_xgb


def _compute_metrics(
    *,
    model_name: str,
    target: str,
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float,
    train_rows: int,
    val_rows: int,
    test_rows: int,
    train_range: str,
    test_range: str,
    importances: np.ndarray,
) -> MLBacktestMetricsResponse:
    y_pred = (y_prob >= threshold).astype(int)
    top_idx = np.argsort(importances)[::-1][:10]
    top_features = [
        {"feature": FEATURE_COLUMNS[int(i)], "importance": round(float(importances[int(i)]), 4)}
        for i in top_idx
    ]
    return MLBacktestMetricsResponse(
        model_name=model_name,
        target=target,
        train_rows=train_rows,
        val_rows=val_rows,
        test_rows=test_rows,
        train_time_range=train_range,
        test_time_range=test_range,
        precision=round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        recall=round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        f1=round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        roc_auc=round(float(roc_auc_score(y_true, y_prob)), 4),
        pr_auc=round(float(average_precision_score(y_true, y_prob)), 4),
        brier_score=round(float(brier_score_loss(y_true, y_prob)), 4),
        top_features=top_features,
    )


def _tune_threshold(y_val: np.ndarray, p_val: np.ndarray) -> float:
    best_t = 0.5
    best_f1 = -1.0
    for t in np.linspace(0.25, 0.75, 51):
        score = f1_score(y_val, (p_val >= t).astype(int), zero_division=0)
        if score > best_f1:
            best_f1 = score
            best_t = float(t)
    return round(best_t, 3)


def train_models_on_frames(
    *,
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    test_df: pd.DataFrame,
    train_range: str,
    test_range: str,
    train_weights: np.ndarray | None = None,
) -> tuple[dict[str, Any], list[MLBacktestMetricsResponse]]:
    """Fit and evaluate LightGBM+XGBoost real-time and 72h ensembles on split DataFrames."""
    X_train = train_df[FEATURE_COLUMNS]
    X_val = val_df[FEATURE_COLUMNS]
    X_test = test_df[FEATURE_COLUMNS]

    fit_kwargs: dict[str, Any] = {}
    if train_weights is not None:
        fit_kwargs["sample_weight"] = train_weights

    # 1. Real-time fault predictor (LightGBM + XGBoost ensemble)
    rt_lgb = LGBMClassifier(
        n_estimators=220,
        learning_rate=0.05,
        num_leaves=31,
        subsample_for_bin=2000,
        class_weight="balanced",
        random_state=42,
        verbose=-1,
    )
    rt_lgb.fit(X_train, train_df["y_realtime"], **fit_kwargs)

    rt_xgb = XGBClassifier(
        n_estimators=200,
        learning_rate=0.05,
        max_depth=5,
        subsample=0.9,
        colsample_bytree=0.9,
        eval_metric="logloss",
        random_state=42,
    )
    rt_xgb.fit(X_train, train_df["y_realtime"], **fit_kwargs)
    rt_ensemble = ModelEnsembleWrapper(rt_lgb, rt_xgb, lgb_weight=0.5)
    rt_thresh = _tune_threshold(
        val_df["y_realtime"].to_numpy(), rt_ensemble.predict_proba_positive(X_val)
    )
    rt_importances = 0.5 * (
        rt_lgb.feature_importances_ / max(1.0, float(rt_lgb.feature_importances_.sum()))
    ) + 0.5 * (rt_xgb.feature_importances_ / max(1.0, float(rt_xgb.feature_importances_.sum())))
    rt_metrics = _compute_metrics(
        model_name="LightGBM+XGBoost Ensemble (Real-Time)",
        target="node_agent_verdict",
        y_true=test_df["y_realtime"].to_numpy(),
        y_prob=rt_ensemble.predict_proba_positive(X_test),
        threshold=rt_thresh,
        train_rows=len(train_df),
        val_rows=len(val_df),
        test_rows=len(test_df),
        train_range=train_range,
        test_range=test_range,
        importances=rt_importances,
    )

    # 2. 72-hour future-horizon predictor (LightGBM + XGBoost ensemble)
    f72_lgb = LGBMClassifier(
        n_estimators=320,
        learning_rate=0.04,
        num_leaves=31,
        min_child_samples=15,
        subsample=0.85,
        colsample_bytree=0.85,
        class_weight="balanced",
        random_state=42,
        verbose=-1,
    )
    f72_lgb.fit(X_train, train_df["y_72h"], **fit_kwargs)

    f72_xgb = XGBClassifier(
        n_estimators=280,
        learning_rate=0.04,
        max_depth=5,
        subsample=0.85,
        colsample_bytree=0.85,
        eval_metric="logloss",
        random_state=42,
    )
    f72_xgb.fit(X_train, train_df["y_72h"], **fit_kwargs)
    f72_ensemble = ModelEnsembleWrapper(f72_lgb, f72_xgb, lgb_weight=0.55)
    f72_thresh = _tune_threshold(
        val_df["y_72h"].to_numpy(), f72_ensemble.predict_proba_positive(X_val)
    )
    f72_importances = 0.55 * (
        f72_lgb.feature_importances_ / max(1.0, float(f72_lgb.feature_importances_.sum()))
    ) + 0.45 * (f72_xgb.feature_importances_ / max(1.0, float(f72_xgb.feature_importances_.sum())))
    f72_metrics = _compute_metrics(
        model_name="LightGBM+XGBoost Ensemble (72h Horizon)",
        target="failure_within_72h",
        y_true=test_df["y_72h"].to_numpy(),
        y_prob=f72_ensemble.predict_proba_positive(X_test),
        threshold=f72_thresh,
        train_rows=len(train_df),
        val_rows=len(val_df),
        test_rows=len(test_df),
        train_range=train_range,
        test_range=test_range,
        importances=f72_importances,
    )

    bundle = {
        "feature_columns": list(FEATURE_COLUMNS),
        "realtime_model": rt_ensemble,
        "realtime_threshold": rt_thresh,
        "future_72h_model": f72_ensemble,
        "future_72h_threshold": f72_thresh,
    }
    return bundle, [rt_metrics, f72_metrics]


def train_and_persist_models(
    repo: DatasetRepository | None = None,
    model_dir: Path | None = None,
) -> tuple[dict[str, Any], list[MLBacktestMetricsResponse]]:
    """Train both real-time and 72h future-risk models using strict chronological split."""
    repo = repo or get_dataset_repo()
    settings = get_settings()
    out_dir = model_dir or settings.model_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    df_raw = repo.node_failure_df.copy()
    feat_df = engineer_node_failure_features(df_raw)
    feat_df["y_realtime"] = (feat_df["node_agent_verdict"] == "FAIL").astype(int)
    feat_df["y_72h"] = feat_df["failure_within_72h"].astype(int)

    # Strict chronological split by timestamp_utc (no random shuffling)
    timestamps = sorted(feat_df["timestamp_utc"].unique().tolist())
    n_ts = len(timestamps)
    train_end = int(n_ts * 0.65)
    val_end = int(n_ts * 0.80)

    train_ts = set(timestamps[:train_end])
    val_ts = set(timestamps[train_end:val_end])
    test_ts = set(timestamps[val_end:])

    train_df = feat_df[feat_df["timestamp_utc"].isin(train_ts)]
    val_df = feat_df[feat_df["timestamp_utc"].isin(val_ts)]
    test_df = feat_df[feat_df["timestamp_utc"].isin(test_ts)]

    train_range = f"{timestamps[0]} -> {timestamps[train_end - 1]}"
    test_range = f"{timestamps[val_end]} -> {timestamps[-1]}"

    bundle, metrics_list = train_models_on_frames(
        train_df=train_df,
        val_df=val_df,
        test_df=test_df,
        train_range=train_range,
        test_range=test_range,
    )
    rt_metrics, f72_metrics = metrics_list

    joblib.dump(bundle, out_dir / BUNDLE_FILENAME)
    (out_dir / METRICS_FILENAME).write_text(
        json.dumps([m.model_dump() for m in metrics_list], indent=2),
        encoding="utf-8",
    )
    logger.info(
        "Trained & persisted ML models | RT F1=%.4f ROC=%.4f | 72h P=%.4f R=%.4f F1=%.4f ROC=%.4f",
        rt_metrics.f1,
        rt_metrics.roc_auc,
        f72_metrics.precision,
        f72_metrics.recall,
        f72_metrics.f1,
        f72_metrics.roc_auc,
    )
    return bundle, metrics_list


_CACHED_BUNDLE: dict[str, Any] | None = None
_CACHED_METRICS: list[MLBacktestMetricsResponse] | None = None


def reload_models_from_bundle(
    bundle: dict[str, Any],
    metrics_list: list[MLBacktestMetricsResponse] | None = None,
    *,
    save_default: bool = True,
    model_dir: Path | None = None,
) -> tuple[dict[str, Any], list[MLBacktestMetricsResponse]]:
    """Atomically swap the live cached ML bundle in memory and optionally persist default disk files."""
    global _CACHED_BUNDLE, _CACHED_METRICS
    out_dir = model_dir or get_settings().model_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if save_default:
        joblib.dump(bundle, out_dir / BUNDLE_FILENAME)
        if metrics_list is not None:
            (out_dir / METRICS_FILENAME).write_text(
                json.dumps([m.model_dump() for m in metrics_list], indent=2),
                encoding="utf-8",
            )
    _CACHED_BUNDLE = bundle
    if metrics_list is not None:
        _CACHED_METRICS = metrics_list
    elif _CACHED_METRICS is None and (out_dir / METRICS_FILENAME).exists():
        raw_metrics = json.loads((out_dir / METRICS_FILENAME).read_text(encoding="utf-8"))
        _CACHED_METRICS = [MLBacktestMetricsResponse(**item) for item in raw_metrics]
    return _CACHED_BUNDLE, _CACHED_METRICS or []


def ensure_models_loaded(force_retrain: bool = False) -> tuple[dict[str, Any], list[MLBacktestMetricsResponse]]:
    """Load cached ML models from disk or train & persist if missing or feature schema changed."""
    global _CACHED_BUNDLE, _CACHED_METRICS
    if (
        not force_retrain
        and _CACHED_BUNDLE is not None
        and _CACHED_METRICS is not None
        and list(_CACHED_BUNDLE.get("feature_columns", [])) == list(FEATURE_COLUMNS)
    ):
        return _CACHED_BUNDLE, _CACHED_METRICS

    out_dir = get_settings().model_dir
    bundle_path = out_dir / BUNDLE_FILENAME
    metrics_path = out_dir / METRICS_FILENAME

    if not force_retrain and bundle_path.exists() and metrics_path.exists():
        loaded_bundle = joblib.load(bundle_path)
        if list(loaded_bundle.get("feature_columns", [])) == list(FEATURE_COLUMNS):
            _CACHED_BUNDLE = loaded_bundle
            raw_metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            _CACHED_METRICS = [MLBacktestMetricsResponse(**item) for item in raw_metrics]
            return _CACHED_BUNDLE, _CACHED_METRICS

    _CACHED_BUNDLE, _CACHED_METRICS = train_and_persist_models()
    return _CACHED_BUNDLE, _CACHED_METRICS


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _, metrics = train_and_persist_models()
    for m in metrics:
        print(m.model_dump_json(indent=2))
