#!/usr/bin/env python3
"""
Train the Enterprise Task Delay Prediction model using scikit-learn.

Usage:
    python scripts/train_model.py
    python scripts/train_model.py --data path/to/operations.csv --target Days_Delayed
"""
import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))

    from app.services.ml_service import DEFAULT_DATASET_PATH, DEFAULT_TARGET, MODEL_DIR, train_delay_model

    parser = argparse.ArgumentParser(description="Train Enterprise Task Delay ML model")
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help="Path to training CSV dataset",
    )
    parser.add_argument(
        "--target",
        default=DEFAULT_TARGET,
        help="Target column to predict",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=MODEL_DIR,
        help="Directory to write trained model artifact and metadata",
    )
    args = parser.parse_args()

    result = train_delay_model(
        dataset_path=args.data,
        target_col=args.target,
        model_dir=args.output_dir,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
