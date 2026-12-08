"""Self-learning feedback capture, weighted replay-buffer retraining, regression guard & rollback."""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import joblib
import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from backend.core.audit_log import write_triage_audit_log
from backend.core.config import get_settings
from backend.core.database import SessionLocal
from backend.core.datasets import DatasetRepository, get_dataset_repo
from backend.core.models_ml_feedback import MLFeedbackSampleModel, MLModelVersionModel
from backend.core.schemas import (
    MLFeedbackSampleSchema,
    MLModelVersionSchema,
    MLSelfLearningStatusResponse,
)
from backend.ml.features import engineer_node_failure_features
from backend.ml.train import (
    BUNDLE_FILENAME,
    ensure_models_loaded,
    reload_models_from_bundle,
    train_models_on_frames,
)

logger = logging.getLogger(__name__)

RETRAIN_FEEDBACK_THRESHOLD = 5
_RETRAIN_LOCK = threading.Lock()


def _utc_now_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _verdict_to_targets(operator_verdict: str) -> tuple[int, int, float]:
    v = (operator_verdict or "").upper().strip()
    if v == "CONFIRMED_FAULT":
        return 1, 1, 2.0
    if v == "PREEMPTIVE_CONFIRMED_72H":
        return 0, 1, 1.8
    return 0, 0, 1.6


def _select_pre_fix_snapshot(
    node_id: str,
    repo: DatasetRepository,
    engine_tick_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Select strictly pre-fix node telemetry (worst failing/stressed GPU for node_id)."""
    source_df = None
    if engine_tick_df is not None and not engine_tick_df.empty and "node_id" in engine_tick_df.columns:
        sub = engine_tick_df[engine_tick_df["node_id"] == node_id]
        if not sub.empty:
            source_df = sub

    if source_df is None:
        nf_df = repo.node_failure_df
        sub = nf_df[nf_df["node_id"] == node_id]
        if sub.empty:
            sub = nf_df
        latest_ts = sub["timestamp_utc"].max()
        source_df = sub[sub["timestamp_utc"] == latest_ts]

    # Pick the GPU row with highest fault severity / XID / HBM remap
    ranked = source_df.copy()
    ranked["_rank"] = (
        pd.to_numeric(ranked.get("xid_error_code", 0), errors="coerce").fillna(0) * 10.0
        + pd.to_numeric(ranked.get("hbm_remapped_rows", 0), errors="coerce").fillna(0)
        + pd.to_numeric(ranked.get("pcie_replay_per_min", 0), errors="coerce").fillna(0) * 5.0
        + pd.to_numeric(ranked.get("gpu_temp_c", 0), errors="coerce").fillna(0) * 0.2
    )
    best = ranked.sort_values("_rank", ascending=False).iloc[0].to_dict()
    return best


def get_node_feedback_priors(db: Session) -> dict[str, tuple[int, int]]:
    """Return {node_id: (prior_verified_fault_fixes, prior_false_positive_clears)} strictly from saved history."""
    rows = db.query(
        MLFeedbackSampleModel.node_id,
        MLFeedbackSampleModel.verified_y_realtime,
        MLFeedbackSampleModel.verified_y_72h,
    ).all()
    priors: dict[str, list[int]] = {}
    for nid, y_rt, y_72 in rows:
        bucket = priors.setdefault(str(nid), [0, 0])
        if int(y_rt) == 1 or int(y_72) == 1:
            bucket[0] += 1
        else:
            bucket[1] += 1
    return {k: (v[0], v[1]) for k, v in priors.items()}


def record_fix_feedback(
    db: Session,
    *,
    node_id: str,
    source_event_type: str,
    source_ref_id: str,
    resolution_strategy: str,
    operator_verdict: str,
    notes: str = "",
    repo: DatasetRepository | None = None,
    engine_tick_df: pd.DataFrame | None = None,
    commit: bool = True,
) -> MLFeedbackSampleModel | None:
    """Capture a leak-free pre-fix telemetry snapshot labeled with verified fix outcome."""
    if not node_id:
        return None
    repo = repo or get_dataset_repo()

    # Deduplicate same source event ref so replays do not flood duplicate feedback
    if source_ref_id:
        existing = (
            db.query(MLFeedbackSampleModel)
            .filter(
                MLFeedbackSampleModel.source_event_type == source_event_type,
                MLFeedbackSampleModel.source_ref_id == source_ref_id,
            )
            .first()
        )
        if existing is not None:
            return existing

    # Read historical prior counters BEFORE inserting the new sample (strict causality)
    priors = get_node_feedback_priors(db).get(node_id, (0, 0))
    snap = _select_pre_fix_snapshot(node_id, repo, engine_tick_df=engine_tick_df)
    y_rt, y_72, weight = _verdict_to_targets(operator_verdict)

    sample = MLFeedbackSampleModel(
        feedback_id=f"MLF-{uuid.uuid4().hex[:10].upper()}",
        captured_at=_utc_now_str(),
        timestamp_utc=str(snap.get("timestamp_utc", _utc_now_str())),
        region=str(snap.get("region", "US-EAST")),
        cluster_id=str(snap.get("cluster_id", "cw-cls-01")),
        node_id=node_id,
        gpu_id=str(snap.get("gpu_id", f"{node_id}-gpu-0")),
        gpu_model=str(snap.get("gpu_model", "H100_SXM5_80GB")),
        gpu_count=int(snap.get("gpu_count", 8)),
        part_age_days=int(snap.get("part_age_days", 180)),
        manufacturing_batch_id=str(snap.get("manufacturing_batch_id", "BATCH-STD")),
        prior_repair_count=int(snap.get("prior_repair_count", 0)),
        active_job_id=str(snap.get("active_job_id", "IDLE_NO_JOB")),
        node_uptime_hours=float(snap.get("node_uptime_hours", 120.0)),
        gpu_temp_c=float(snap.get("gpu_temp_c", 62.0)),
        gpu_power_w=float(snap.get("gpu_power_w", 380.0)),
        xid_error_code=int(snap.get("xid_error_code", 0)),
        sram_dbe_count=int(snap.get("sram_dbe_count", 0)),
        hbm_remapped_rows=int(snap.get("hbm_remapped_rows", 0)),
        row_remap_pending_flag=str(snap.get("row_remap_pending_flag", "NO")),
        pcie_replay_per_min=float(snap.get("pcie_replay_per_min", 0.0)),
        pcie_link_gen_width=str(snap.get("pcie_link_gen_width", "Gen5_x16")),
        nvlink_crc_flit_errors=int(snap.get("nvlink_crc_flit_errors", 0)),
        nvlink_active_links=int(snap.get("nvlink_active_links", 18)),
        ib_port_rate_gbps=int(snap.get("ib_port_rate_gbps", 400)),
        ib_symbol_errors_15m=int(snap.get("ib_symbol_errors_15m", 0)),
        gpu_utilization_pct=float(snap.get("gpu_utilization_pct", 75.0)),
        source_event_type=source_event_type,
        source_ref_id=source_ref_id,
        resolution_strategy=resolution_strategy,
        operator_verdict=operator_verdict,
        verified_y_realtime=y_rt,
        verified_y_72h=y_72,
        prior_verified_fault_fixes=priors[0],
        prior_false_positive_clears=priors[1],
        sample_weight=weight,
        consumed_in_version="",
        notes=notes,
    )
    db.add(sample)
    write_triage_audit_log(
        db,
        event_type="ML_FEEDBACK_CAPTURED",
        actor_type="AI_AGENT",
        actor_id="agent1-self-learning@coreweave-ai.ops",
        actor_role="ai_autonomous",
        cluster_id=sample.cluster_id,
        node_id=node_id,
        previous_state="UNLABELED_TELEMETRY",
        new_state=operator_verdict,
        resolution_strategy=resolution_strategy,
        summary=(
            f"Captured leak-free pre-fix snapshot {sample.feedback_id} for {node_id} "
            f"({operator_verdict} from {source_event_type}, y_rt={y_rt}, y_72h={y_72})."
        ),
        details={"source_ref_id": source_ref_id, "sample_weight": weight},
    )
    if commit:
        db.commit()
        db.refresh(sample)
    return sample


def _next_version_tag(db: Session) -> str:
    count = db.query(MLModelVersionModel).count()
    return f"v{count + 1}"


def run_self_learning_retrain(
    *,
    db_factory: Callable[[], Session] = SessionLocal,
    repo: DatasetRepository | None = None,
    model_dir: Path | None = None,
    trigger_reason: str = "MANUAL_RETRAIN",
    force: bool = False,
) -> dict[str, Any]:
    """Run replay-buffer retraining merging historical baseline + verified ML feedback, guarded by frozen holdout."""
    with _RETRAIN_LOCK:
        repo = repo or get_dataset_repo()
        settings = get_settings()
        out_dir = model_dir or settings.model_dir
        out_dir.mkdir(parents=True, exist_ok=True)

        db = db_factory()
        try:
            unconsumed = (
                db.query(MLFeedbackSampleModel)
                .filter(MLFeedbackSampleModel.consumed_in_version == "")
                .order_by(MLFeedbackSampleModel.id.asc())
                .all()
            )
            all_feedback = (
                db.query(MLFeedbackSampleModel)
                .order_by(MLFeedbackSampleModel.id.asc())
                .all()
            )
            if not force and not all_feedback:
                return {"status": "SKIPPED_NO_FEEDBACK", "version_tag": ""}

            current_champ = (
                db.query(MLModelVersionModel)
                .filter(MLModelVersionModel.is_active == True)  # noqa: E712
                .order_by(MLModelVersionModel.id.desc())
                .first()
            )

            # Build baseline chronological split & freeze golden holdout test_df untouched
            df_raw = repo.node_failure_df.copy()
            feat_base = engineer_node_failure_features(df_raw)
            feat_base["y_realtime"] = (feat_base["node_agent_verdict"] == "FAIL").astype(int)
            feat_base["y_72h"] = feat_base["failure_within_72h"].astype(int)

            timestamps = sorted(feat_base["timestamp_utc"].unique().tolist())
            n_ts = len(timestamps)
            train_end = int(n_ts * 0.65)
            val_end = int(n_ts * 0.80)
            train_ts = set(timestamps[:train_end])
            val_ts = set(timestamps[train_end:val_end])
            test_ts = set(timestamps[val_end:])

            base_train = feat_base[feat_base["timestamp_utc"].isin(train_ts)].copy()
            base_val = feat_base[feat_base["timestamp_utc"].isin(val_ts)].copy()
            frozen_test = feat_base[feat_base["timestamp_utc"].isin(test_ts)].copy()

            if all_feedback:
                fb_records = [
                    {
                        "timestamp_utc": r.timestamp_utc,
                        "region": r.region,
                        "cluster_id": r.cluster_id,
                        "node_id": r.node_id,
                        "gpu_id": r.gpu_id,
                        "gpu_model": r.gpu_model,
                        "gpu_count": r.gpu_count,
                        "part_age_days": r.part_age_days,
                        "manufacturing_batch_id": r.manufacturing_batch_id,
                        "prior_repair_count": r.prior_repair_count,
                        "active_job_id": r.active_job_id,
                        "node_uptime_hours": r.node_uptime_hours,
                        "gpu_temp_c": r.gpu_temp_c,
                        "gpu_power_w": r.gpu_power_w,
                        "xid_error_code": r.xid_error_code,
                        "sram_dbe_count": r.sram_dbe_count,
                        "hbm_remapped_rows": r.hbm_remapped_rows,
                        "row_remap_pending_flag": r.row_remap_pending_flag,
                        "pcie_replay_per_min": r.pcie_replay_per_min,
                        "pcie_link_gen_width": r.pcie_link_gen_width,
                        "nvlink_crc_flit_errors": r.nvlink_crc_flit_errors,
                        "nvlink_active_links": r.nvlink_active_links,
                        "ib_port_rate_gbps": r.ib_port_rate_gbps,
                        "ib_symbol_errors_15m": r.ib_symbol_errors_15m,
                        "gpu_utilization_pct": r.gpu_utilization_pct,
                        "prior_verified_fault_fixes": r.prior_verified_fault_fixes,
                        "prior_false_positive_clears": r.prior_false_positive_clears,
                        "y_realtime": r.verified_y_realtime,
                        "y_72h": r.verified_y_72h,
                        "_weight": r.sample_weight,
                    }
                    for r in all_feedback
                ]
                fb_df = engineer_node_failure_features(pd.DataFrame(fb_records))
                fb_df["y_realtime"] = [rec["y_realtime"] for rec in fb_records]
                fb_df["y_72h"] = [rec["y_72h"] for rec in fb_records]
                fb_df["_weight"] = [rec["_weight"] for rec in fb_records]

                # Split 80% of feedback into weighted replay training and 20% into threshold calibration val
                split_idx = max(1, int(len(fb_df) * 0.8))
                fb_train = fb_df.iloc[:split_idx].copy()
                fb_val = fb_df.iloc[split_idx:].copy() if len(fb_df) > 1 else pd.DataFrame()

                base_train["_weight"] = 1.0
                merged_train = pd.concat([base_train, fb_train], ignore_index=True)
                train_weights = merged_train["_weight"].to_numpy(dtype=float)
                merged_val = pd.concat([base_val, fb_val], ignore_index=True) if not fb_val.empty else base_val
            else:
                merged_train = base_train
                merged_val = base_val
                train_weights = None

            train_range = f"{timestamps[0]} -> {timestamps[train_end - 1]} (+{len(all_feedback)} feedback)"
            test_range = f"{timestamps[val_end]} -> {timestamps[-1]} (Frozen Holdout)"

            bundle, metrics_list = train_models_on_frames(
                train_df=merged_train,
                val_df=merged_val,
                test_df=frozen_test,
                train_range=train_range,
                test_range=test_range,
                train_weights=train_weights,
            )
            rt_metrics, f72_metrics = metrics_list

            # Golden holdout regression guard
            prev_rt_f1 = current_champ.realtime_f1 if current_champ else 0.90
            prev_rt_auc = current_champ.realtime_roc_auc if current_champ else 0.95
            prev_f72_f1 = current_champ.future_72h_f1 if current_champ else 0.75
            prev_f72_auc = current_champ.future_72h_roc_auc if current_champ else 0.80

            rt_ok = (rt_metrics.f1 >= max(0.90, prev_rt_f1 - 0.015)) and (
                rt_metrics.roc_auc >= max(0.95, prev_rt_auc - 0.01)
            )
            f72_ok = (f72_metrics.f1 >= max(0.75, prev_f72_f1 - 0.02)) and (
                f72_metrics.roc_auc >= max(0.80, prev_f72_auc - 0.015)
            )
            passed_guard = bool(rt_ok and f72_ok)

            version_tag = _next_version_tag(db)
            version_file = f"node_failure_models_{version_tag}.joblib"
            version_path = out_dir / version_file
            joblib.dump(bundle, version_path)

            if passed_guard:
                if current_champ is not None:
                    current_champ.is_active = False
                    if current_champ.promotion_status == "ACTIVE":
                        current_champ.promotion_status = "ARCHIVED"
                # Persist & hot-swap live default bundle + memory cache
                reload_models_from_bundle(bundle, metrics_list, save_default=True, model_dir=out_dir)

                new_ver = MLModelVersionModel(
                    version_tag=version_tag,
                    trigger_reason=trigger_reason,
                    training_rows_count=len(merged_train),
                    feedback_rows_count=len(all_feedback),
                    realtime_f1=rt_metrics.f1,
                    realtime_roc_auc=rt_metrics.roc_auc,
                    future_72h_f1=f72_metrics.f1,
                    future_72h_roc_auc=f72_metrics.roc_auc,
                    promotion_status="ACTIVE",
                    is_active=True,
                    bundle_path=version_file,
                    notes=(
                        f"Promoted via replay-buffer self-learning ({len(unconsumed)} newly verified outcomes, "
                        f"RT F1={rt_metrics.f1:.4f}, 72h AUC={f72_metrics.roc_auc:.4f})."
                    ),
                )
                db.add(new_ver)
                for fb in unconsumed:
                    fb.consumed_in_version = version_tag
                write_triage_audit_log(
                    db,
                    event_type="ML_MODEL_PROMOTED",
                    actor_type="AI_AGENT",
                    actor_id="agent1-self-learning@coreweave-ai.ops",
                    actor_role="ai_autonomous",
                    previous_state=current_champ.version_tag if current_champ else "v1",
                    new_state=version_tag,
                    resolution_strategy="REPLAY_BUFFER_RETRAIN",
                    summary=(
                        f"Self-learning candidate {version_tag} passed golden holdout guard and hot-swapped live "
                        f"(RT F1={rt_metrics.f1:.4f}, 72h AUC={f72_metrics.roc_auc:.4f}, feedback={len(all_feedback)})."
                    ),
                    details={"trigger": trigger_reason, "unconsumed": len(unconsumed)},
                )
                db.commit()
                return {
                    "status": "PROMOTED",
                    "version_tag": version_tag,
                    "realtime_f1": rt_metrics.f1,
                    "future_72h_roc_auc": f72_metrics.roc_auc,
                }

            # Rejected on regression — champion stays untouched
            rej_ver = MLModelVersionModel(
                version_tag=version_tag,
                trigger_reason=trigger_reason,
                training_rows_count=len(merged_train),
                feedback_rows_count=len(all_feedback),
                realtime_f1=rt_metrics.f1,
                realtime_roc_auc=rt_metrics.roc_auc,
                future_72h_f1=f72_metrics.f1,
                future_72h_roc_auc=f72_metrics.roc_auc,
                promotion_status="REJECTED_REGRESSION",
                is_active=False,
                bundle_path=version_file,
                notes="Candidate fell below Golden Holdout guard threshold; champion preserved.",
            )
            db.add(rej_ver)
            write_triage_audit_log(
                db,
                event_type="ML_MODEL_REGRESSION_REJECTED",
                actor_type="AI_AGENT",
                actor_id="agent1-self-learning@coreweave-ai.ops",
                actor_role="ai_autonomous",
                previous_state=current_champ.version_tag if current_champ else "v1",
                new_state="KEPT_CHAMPION",
                summary=(
                    f"Candidate {version_tag} blocked by Golden Holdout regression guard "
                    f"(RT F1={rt_metrics.f1:.4f}, 72h AUC={f72_metrics.roc_auc:.4f})."
                ),
            )
            db.commit()
            return {"status": "REJECTED_REGRESSION", "version_tag": version_tag}
        finally:
            db.close()


def maybe_trigger_auto_retrain(
    db: Session,
    *,
    db_factory: Callable[[], Session] = SessionLocal,
    trigger_reason: str = "AUTO_FEEDBACK_THRESHOLD",
) -> bool:
    """Spawn background retrain when unconsumed verified outcomes reach threshold."""
    unconsumed_count = (
        db.query(MLFeedbackSampleModel)
        .filter(MLFeedbackSampleModel.consumed_in_version == "")
        .count()
    )
    if unconsumed_count < RETRAIN_FEEDBACK_THRESHOLD or _RETRAIN_LOCK.locked():
        return False

    t = threading.Thread(
        target=run_self_learning_retrain,
        kwargs={"db_factory": db_factory, "trigger_reason": trigger_reason, "force": True},
        daemon=True,
    )
    t.start()
    return True


def rollback_model_version(db: Session, target_version: str, actor_email: str) -> MLModelVersionModel:
    """Restore an archived/earlier model version live without restarting the server."""
    target = (
        db.query(MLModelVersionModel)
        .filter(MLModelVersionModel.version_tag == target_version)
        .first()
    )
    if target is None:
        raise ValueError(f"Model version {target_version} not found.")

    out_dir = get_settings().model_dir
    bundle_file = out_dir / (target.bundle_path or BUNDLE_FILENAME)
    if not bundle_file.exists():
        # Fall back to default bundle if v1 baseline archive hadn't been copied separately
        bundle_file = out_dir / BUNDLE_FILENAME
    if not bundle_file.exists():
        raise FileNotFoundError(f"Saved model file not found for {target_version}")

    loaded = joblib.load(bundle_file)
    prev_active = (
        db.query(MLModelVersionModel)
        .filter(MLModelVersionModel.is_active == True)  # noqa: E712
        .all()
    )
    prev_tag = prev_active[0].version_tag if prev_active else "unknown"
    for row in prev_active:
        row.is_active = False
        if row.promotion_status == "ACTIVE":
            row.promotion_status = "ARCHIVED"

    target.is_active = True
    target.promotion_status = "ACTIVE"

    reload_models_from_bundle(loaded, None, save_default=True, model_dir=out_dir)
    write_triage_audit_log(
        db,
        event_type="ML_MODEL_ROLLBACK",
        actor_type="OPERATOR",
        actor_id=actor_email,
        actor_role="admin",
        previous_state=prev_tag,
        new_state=target_version,
        summary=f"Rolled back live Node Failure predictor from {prev_tag} to {target_version}.",
    )
    db.commit()
    db.refresh(target)
    return target


def get_self_learning_status(db: Session) -> MLSelfLearningStatusResponse:
    """Summarize active version, buffered feedback stats, and version evolution history."""
    # Ensure baseline v1 is loaded so live cache matches disk
    ensure_models_loaded()

    active_row = (
        db.query(MLModelVersionModel)
        .filter(MLModelVersionModel.is_active == True)  # noqa: E712
        .order_by(MLModelVersionModel.id.desc())
        .first()
    )
    versions = (
        db.query(MLModelVersionModel)
        .order_by(MLModelVersionModel.id.desc())
        .limit(20)
        .all()
    )
    recent_fb = (
        db.query(MLFeedbackSampleModel)
        .order_by(MLFeedbackSampleModel.id.desc())
        .limit(25)
        .all()
    )
    total_fb = db.query(MLFeedbackSampleModel).count()
    unconsumed_fb = (
        db.query(MLFeedbackSampleModel)
        .filter(MLFeedbackSampleModel.consumed_in_version == "")
        .count()
    )
    confirmed_fb = (
        db.query(MLFeedbackSampleModel)
        .filter(
            (MLFeedbackSampleModel.verified_y_realtime == 1)
            | (MLFeedbackSampleModel.verified_y_72h == 1)
        )
        .count()
    )
    fp_fb = total_fb - confirmed_fb

    return MLSelfLearningStatusResponse(
        active_version=active_row.version_tag if active_row else "v1",
        unconsumed_feedback_count=unconsumed_fb,
        retrain_threshold=RETRAIN_FEEDBACK_THRESHOLD,
        total_feedback_samples=total_fb,
        confirmed_fault_samples=confirmed_fb,
        false_positive_samples=fp_fb,
        auto_retrain_enabled=True,
        versions=[MLModelVersionSchema.model_validate(v) for v in versions],
        recent_feedback=[MLFeedbackSampleSchema.model_validate(f) for f in recent_fb],
    )
