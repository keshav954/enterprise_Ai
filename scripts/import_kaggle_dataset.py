#!/usr/bin/env python3
"""
Download and prepare the real Kaggle DataCo Supply Chain dataset
(`shashwatwork/dataco-smart-supply-chain-for-big-data-analysis`)
for the Task Delay Prediction ML pipeline.

Usage:
    python scripts/import_kaggle_dataset.py --train
    python scripts/import_kaggle_dataset.py --max-rows 50000 --train
    python scripts/import_kaggle_dataset.py --csv path/to/DataCoSupplyChainDataset.csv --train
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_KAGGLE_SLUG = "shashwatwork/dataco-smart-supply-chain-for-big-data-analysis"
DEFAULT_ZIP_MEMBER = "DataCoSupplyChainDataset.csv"
RAW_DIR = PROJECT_ROOT / "data" / "datasets"
DEFAULT_OUTPUT_CSV = RAW_DIR / "kaggle_operations_tasks.csv"

REQUIRED_DATACO_COLUMNS = [
    "Department Name",
    "Shipping Mode",
    "Delivery Status",
    "Order Status",
    "Order Item Total",
    "Days for shipment (scheduled)",
    "Days for shipping (real)",
    "Order Item Quantity",
    "Category Id",
    "Order Item Discount Rate",
]

PRIORITY_MAP = {
    "Same Day": "Critical",
    "First Class": "High",
    "Second Class": "Medium",
    "Standard Class": "Low",
}

ORDER_STATUS_COMPLETION = {
    "COMPLETE": 100,
    "CLOSED": 100,
    "PROCESSING": 65,
    "PAYMENT_REVIEW": 50,
    "PENDING_PAYMENT": 30,
    "PENDING": 25,
    "ON_HOLD": 15,
    "SUSPECTED_FRAUD": 0,
    "CANCELED": 0,
}


def download_kaggle_dataset(
    slug: str = DEFAULT_KAGGLE_SLUG,
    dest_dir: Path = RAW_DIR,
    csv_member: str = DEFAULT_ZIP_MEMBER,
) -> Path:
    """Download public Kaggle dataset ZIP archive via Kaggle API v1 and extract the CSV safely."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    csv_path = dest_dir / csv_member
    zip_path = dest_dir / "kaggle_dataset.zip"
    url = f"https://www.kaggle.com/api/v1/datasets/download/{slug}"

    req = urllib.request.Request(url, headers={"User-Agent": "Enterprise-AI-Employee/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, zip_path.open("wb") as out:
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)

    with zipfile.ZipFile(zip_path) as zf:
        members = zf.namelist()
        target_member = csv_member if csv_member in members else next((m for m in members if m.endswith(".csv")), "")
        if not target_member or ".." in target_member or target_member.startswith("/"):
            raise ValueError(f"Safe CSV member not found in archive: {members}")
        raw_bytes = zf.read(target_member)
        csv_path.write_bytes(raw_bytes)

    return csv_path


def transform_dataco_dataframe(
    raw_df: pd.DataFrame,
    max_rows: int = 25000,
    seed: int = 42,
) -> pd.DataFrame:
    """Map real Kaggle DataCo supply-chain rows cleanly to the 9-column Task Delay ML schema."""
    missing = [col for col in REQUIRED_DATACO_COLUMNS if col not in raw_df.columns]
    if missing:
        raise ValueError(f"Kaggle dataset missing required columns: {', '.join(missing)}")

    filtered = raw_df[raw_df["Delivery Status"].astype(str) != "Shipping canceled"].copy()
    if filtered.empty:
        raise ValueError("No non-canceled records remain after filtering.")

    scheduled_days = pd.to_numeric(filtered["Days for shipment (scheduled)"], errors="coerce")
    real_days = pd.to_numeric(filtered["Days for shipping (real)"], errors="coerce")
    valid = scheduled_days.notna() & real_days.notna()
    filtered = filtered.loc[valid].copy()
    scheduled_days = scheduled_days.loc[valid]
    real_days = real_days.loc[valid]

    out = pd.DataFrame(
        {
            "Department": filtered["Department Name"].astype(str).str.strip().replace("", "Operations"),
            "Priority": filtered["Shipping Mode"].astype(str).str.strip().map(PRIORITY_MAP).fillna("Medium"),
            "Budget": pd.to_numeric(filtered["Order Item Total"], errors="coerce").fillna(0.0).clip(lower=0.0).round(2),
            "Estimated_Hours": (scheduled_days * 24.0).clip(lower=1.0).round(1),
            "Team_Size": pd.to_numeric(filtered["Order Item Quantity"], errors="coerce").fillna(1).clip(lower=1).astype(int),
            "Dependencies_Count": pd.to_numeric(filtered["Category Id"], errors="coerce").fillna(1).clip(lower=0).mod(10).astype(int),
            "Complexity_Score": (
                1.0 + pd.to_numeric(filtered["Order Item Discount Rate"], errors="coerce").fillna(0.0) * 30.0
            ).clip(1.0, 10.0).round(1),
            "Completion_Pct": filtered["Order Status"].astype(str).str.strip().map(ORDER_STATUS_COMPLETION).fillna(50).astype(int),
            "Days_Delayed": (real_days - scheduled_days).clip(lower=0.0).round().astype(int),
        }
    )

    if max_rows > 0 and len(out) > max_rows:
        out = out.sample(n=max_rows, random_state=seed).reset_index(drop=True)
    return out


def prepare_kaggle_dataset(
    slug: str = DEFAULT_KAGGLE_SLUG,
    csv_path: Optional[Path] = None,
    output_csv: Path = DEFAULT_OUTPUT_CSV,
    max_rows: int = 25000,
) -> Path:
    """Download (if csv_path is not given) and write transformed Kaggle ML CSV."""
    src_csv = Path(csv_path) if csv_path else (RAW_DIR / DEFAULT_ZIP_MEMBER)
    if not src_csv.exists():
        src_csv = download_kaggle_dataset(slug=slug, dest_dir=RAW_DIR)

    from app.tools.data_tools import _read_csv_with_fallback

    raw_df = _read_csv_with_fallback(src_csv)
    transformed = transform_dataco_dataframe(raw_df, max_rows=max_rows)
    output_csv = Path(output_csv)
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    transformed.to_csv(output_csv, index=False)
    return output_csv


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Import Kaggle DataCo dataset and optionally train delay ML model.")
    parser.add_argument("--slug", default=DEFAULT_KAGGLE_SLUG, help="Kaggle dataset owner/slug")
    parser.add_argument("--csv", type=Path, default=None, help="Optional local path to DataCoSupplyChainDataset.csv")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_CSV, help="Output CSV path")
    parser.add_argument("--max-rows", type=int, default=25000, help="Max rows to sample (0 = keep all non-canceled)")
    parser.add_argument("--train", action="store_true", help="Train task-delay ML model immediately after import")
    args = parser.parse_args(argv)

    prepared_path = prepare_kaggle_dataset(
        slug=args.slug,
        csv_path=args.csv,
        output_csv=args.output,
        max_rows=args.max_rows,
    )
    print(f"Prepared Kaggle ML dataset at: {prepared_path}")

    if args.train:
        from app.services.ml_service import train_delay_model

        result = train_delay_model(dataset_path=prepared_path)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
