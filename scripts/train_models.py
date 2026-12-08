"""CLI entrypoint to train & persist ML models and print backtest metrics."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ml.train import ensure_models_loaded


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    force = "--force" in sys.argv
    _, metrics = ensure_models_loaded(force_retrain=force)
    for m in metrics:
        print(f"=== {m.model_name} ({m.target}) ===")
        print(f"Train rows: {m.train_rows} ({m.train_time_range})")
        print(f"Test rows:  {m.test_rows} ({m.test_time_range})")
        print(
            f"Precision={m.precision:.4f} | Recall={m.recall:.4f} | "
            f"F1={m.f1:.4f} | ROC-AUC={m.roc_auc:.4f} | PR-AUC={m.pr_auc:.4f}"
        )


if __name__ == "__main__":
    main()
