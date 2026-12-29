"""
Offline unit tests for scripts/import_kaggle_dataset.py (no network access needed in CI).
"""
import numpy as np
import pandas as pd
import pytest

from app.services import ml_service
from scripts.import_kaggle_dataset import prepare_kaggle_dataset, transform_dataco_dataframe


def _make_sample_dataco_df(rows: int = 80) -> pd.DataFrame:
    rng = np.random.default_rng(123)
    ship_modes = rng.choice(["Standard Class", "Second Class", "First Class", "Same Day"], size=rows)
    depts = rng.choice(["Fan Shop", "Apparel", "Technology", "Fitness"], size=rows)
    scheduled = rng.integers(1, 5, size=rows)
    delay = rng.integers(0, 4, size=rows)
    real = scheduled + delay
    delivery_status = ["Late delivery" if d > 0 else "Shipping on time" for d in delay]
    delivery_status[0] = "Shipping canceled"
    return pd.DataFrame(
        {
            "Department Name": depts,
            "Shipping Mode": ship_modes,
            "Delivery Status": delivery_status,
            "Order Status": rng.choice(["COMPLETE", "PROCESSING", "PENDING"], size=rows),
            "Order Item Total": rng.uniform(50.0, 1200.0, size=rows).round(2),
            "Days for shipment (scheduled)": scheduled,
            "Days for shipping (real)": real,
            "Order Item Quantity": rng.integers(1, 6, size=rows),
            "Category Id": rng.integers(1, 30, size=rows),
            "Order Item Discount Rate": rng.uniform(0.0, 0.25, size=rows).round(2),
        }
    )


def test_transform_dataco_filters_canceled_and_maps_features(tmp_path):
    raw_df = _make_sample_dataco_df(rows=60)
    transformed = transform_dataco_dataframe(raw_df, max_rows=40, seed=42)

    assert len(transformed) == 40
    for col in ml_service.ALL_FEATURES + [ml_service.DEFAULT_TARGET]:
        assert col in transformed.columns
    assert (transformed["Days_Delayed"] >= 0).all()
    assert set(transformed["Priority"]).issubset({"Low", "Medium", "High", "Critical"})


def test_transform_dataco_rejects_missing_columns():
    bad_df = pd.DataFrame({"Department Name": ["Apparel"], "Order Status": ["COMPLETE"]})
    with pytest.raises(ValueError, match="missing required columns"):
        transform_dataco_dataframe(bad_df)


def test_prepare_and_train_with_local_kaggle_csv(monkeypatch, tmp_path):
    raw_csv = tmp_path / "DataCoSupplyChainDataset.csv"
    _make_sample_dataco_df(rows=90).to_csv(raw_csv, index=False, encoding="latin-1")

    prepared_csv = tmp_path / "kaggle_operations_tasks.csv"
    out = prepare_kaggle_dataset(csv_path=raw_csv, output_csv=prepared_csv, max_rows=60)
    assert out == prepared_csv
    assert prepared_csv.exists()

    monkeypatch.setattr(ml_service, "MODEL_DIR", tmp_path / "models")
    monkeypatch.setattr(ml_service, "_cached_bundle", None)
    monkeypatch.setattr(ml_service, "_cached_mtime", None)

    train_res = ml_service.train_delay_model(dataset_path=prepared_csv, model_dir=tmp_path / "models")
    assert train_res["status"] == "success"
    assert train_res["dataset"] == "kaggle_operations_tasks.csv"
    assert train_res["dataset_rows"] == 60
