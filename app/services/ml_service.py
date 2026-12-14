"""
Predictive ML Service for Enterprise AI Employee.
Trains and serves a scikit-learn pipeline to predict task schedule delays (Days_Delayed).
Heavy ML dependencies (scikit-learn, joblib) are imported lazily inside functions
to keep FastAPI startup fast.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MODEL_DIR = PROJECT_ROOT / "data" / "models"
MODEL_FILENAME = "task_delay_model.joblib"
METADATA_FILENAME = "task_delay_metadata.json"
DEFAULT_DATASET_PATH = PROJECT_ROOT / "samples" / "datasets" / "operations_tasks_history.csv"
KAGGLE_DATASET_PATH = PROJECT_ROOT / "data" / "datasets" / "kaggle_operations_tasks.csv"

CATEGORICAL_FEATURES: List[str] = ["Department", "Priority"]
NUMERIC_FEATURES: List[str] = [
    "Budget",
    "Estimated_Hours",
    "Team_Size",
    "Dependencies_Count",
    "Complexity_Score",
    "Completion_Pct",
]
ALL_FEATURES: List[str] = CATEGORICAL_FEATURES + NUMERIC_FEATURES
DEFAULT_TARGET = "Days_Delayed"

_model_lock = threading.Lock()
_train_lock = threading.Lock()
_cached_bundle: Optional[Dict[str, Any]] = None
_cached_mtime: Optional[float] = None


def _classify_risk(predicted_days: float) -> str:
    if predicted_days >= 5.0:
        return "High"
    if predicted_days >= 2.0:
        return "Moderate"
    return "Low"


def train_delay_model(
    dataset_path: Optional[Path] = None,
    target_col: str = DEFAULT_TARGET,
    model_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Train and evaluate a scikit-learn RandomForestRegressor pipeline on an operations CSV,
    then persist the trained model bundle and metadata JSON.
    """
    import joblib
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.impute import SimpleImputer
    from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
    from sklearn.model_selection import cross_val_score, train_test_split
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    from app.tools.data_tools import _read_csv_with_fallback

    src_path = Path(dataset_path) if dataset_path else DEFAULT_DATASET_PATH
    if not src_path.exists() or not src_path.is_file():
        raise FileNotFoundError(f"Training dataset not found: {src_path}")

    df = _read_csv_with_fallback(src_path)
    missing_cols = [c for c in ALL_FEATURES + [target_col] if c not in df.columns]
    if missing_cols:
        raise ValueError(
            f"Dataset '{src_path.name}' is missing required columns: {', '.join(missing_cols)}"
        )

    df = df.dropna(subset=[target_col]).copy()
    if len(df) < 30:
        raise ValueError(f"Dataset must contain at least 30 rows for training (got {len(df)}).")

    X = df[ALL_FEATURES]
    y = pd.to_numeric(df[target_col], errors="coerce")
    valid_mask = y.notna()
    X = X.loc[valid_mask]
    y = y.loc[valid_mask]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    preprocessor = ColumnTransformer(
        transformers=[
            (
                "cat",
                Pipeline([
                    ("imputer", SimpleImputer(strategy="most_frequent")),
                    ("ohe", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                ]),
                CATEGORICAL_FEATURES,
            ),
            (
                "num",
                Pipeline([
                    ("imputer", SimpleImputer(strategy="median")),
                    ("scaler", StandardScaler()),
                ]),
                NUMERIC_FEATURES,
            ),
        ]
    )

    pipeline = Pipeline([
        ("preprocessor", preprocessor),
        (
            "regressor",
            RandomForestRegressor(
                n_estimators=100,
                max_depth=10,
                min_samples_leaf=3,
                random_state=42,
                n_jobs=-1,
            ),
        ),
    ])

    cv_r2_scores = cross_val_score(pipeline, X_train, y_train, cv=5, scoring="r2")
    cv_mae_scores = -cross_val_score(
        pipeline, X_train, y_train, cv=5, scoring="neg_mean_absolute_error"
    )

    pipeline.fit(X_train, y_train)
    preds = pipeline.predict(X_test)

    metrics = {
        "cv_r2_mean": round(float(np.mean(cv_r2_scores)), 4),
        "cv_mae_mean": round(float(np.mean(cv_mae_scores)), 4),
        "test_r2": round(float(r2_score(y_test, preds)), 4),
        "test_mae": round(float(mean_absolute_error(y_test, preds)), 4),
        "test_rmse": round(float(root_mean_squared_error(y_test, preds)), 4),
    }

    trained_at = datetime.now(timezone.utc).isoformat()
    target_dir = Path(model_dir) if model_dir else MODEL_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    model_path = target_dir / MODEL_FILENAME
    metadata_path = target_dir / METADATA_FILENAME

    metadata = {
        "model_type": "RandomForestRegressor",
        "target": target_col,
        "categorical_features": CATEGORICAL_FEATURES,
        "numeric_features": NUMERIC_FEATURES,
        "dataset": src_path.name,
        "dataset_rows": int(len(df)),
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "metrics": metrics,
        "trained_at": trained_at,
    }

    bundle = {"pipeline": pipeline, "metadata": metadata}
    with _model_lock:
        joblib.dump(bundle, model_path, compress=3)
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        global _cached_bundle, _cached_mtime
        if target_dir == MODEL_DIR:
            _cached_bundle = bundle
            _cached_mtime = model_path.stat().st_mtime

    return {
        "status": "success",
        "model_path": str(model_path),
        "metadata_path": str(metadata_path),
        **metadata,
    }


def ensure_default_model_trained(model_dir: Optional[Path] = None) -> Dict[str, Any]:
    """
    Ensure the shared task-delay model is trained and ready for all users on startup.
    If the artifact is already present, returns immediately; otherwise trains from DEFAULT_DATASET_PATH.
    """
    target_dir = Path(model_dir) if model_dir else MODEL_DIR
    model_path = target_dir / MODEL_FILENAME
    if model_path.exists():
        return {"status": "already_trained", **get_model_info(model_dir=target_dir)}

    with _train_lock:
        if model_path.exists():
            return {"status": "already_trained", **get_model_info(model_dir=target_dir)}
        chosen_dataset = KAGGLE_DATASET_PATH if KAGGLE_DATASET_PATH.exists() else DEFAULT_DATASET_PATH
        if not chosen_dataset.exists():
            return {
                "status": "skipped",
                "trained": False,
                "message": f"Default dataset missing: {chosen_dataset}",
            }
        return train_delay_model(dataset_path=chosen_dataset, model_dir=target_dir)


def _load_bundle(model_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    import joblib

    target_dir = Path(model_dir) if model_dir else MODEL_DIR
    model_path = target_dir / MODEL_FILENAME
    if not model_path.exists():
        return None

    mtime = model_path.stat().st_mtime
    with _model_lock:
        global _cached_bundle, _cached_mtime
        if target_dir == MODEL_DIR and _cached_bundle is not None and _cached_mtime == mtime:
            return _cached_bundle
        bundle = joblib.load(model_path)
        if target_dir == MODEL_DIR:
            _cached_bundle = bundle
            _cached_mtime = mtime
        return bundle


def get_model_info(model_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Return trained model status and evaluation metrics without forcing heavy ML imports."""
    target_dir = Path(model_dir) if model_dir else MODEL_DIR
    model_path = target_dir / MODEL_FILENAME
    metadata_path = target_dir / METADATA_FILENAME

    if not model_path.exists():
        return {
            "trained": False,
            "message": "Task delay model is not trained yet. Run `python scripts/train_model.py` or POST /analytics/train.",
        }

    metadata: Dict[str, Any] = {}
    if metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except Exception:
            metadata = {}

    return {
        "trained": True,
        "model_path": str(model_path),
        **metadata,
    }


def predict_delay(
    department: str,
    priority: str,
    budget: float,
    estimated_hours: float = 40.0,
    team_size: int = 3,
    dependencies_count: int = 1,
    complexity_score: float = 5.0,
    completion_pct: float = 0.0,
    model_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run inference using the trained task delay model."""
    bundle = _load_bundle(model_dir=model_dir)
    if bundle is None:
        raise FileNotFoundError(
            "No trained task delay model found. Run `python scripts/train_model.py` or POST /analytics/train first."
        )

    pipeline = bundle["pipeline"]
    metadata = bundle.get("metadata", {})

    input_df = pd.DataFrame([{
        "Department": str(department).strip() or "Operations",
        "Priority": str(priority).strip() or "Medium",
        "Budget": float(budget),
        "Estimated_Hours": float(estimated_hours),
        "Team_Size": max(1, int(team_size)),
        "Dependencies_Count": max(0, int(dependencies_count)),
        "Complexity_Score": float(complexity_score),
        "Completion_Pct": float(np.clip(completion_pct, 0.0, 100.0)),
    }])

    raw_pred = float(pipeline.predict(input_df)[0])
    predicted_days = round(max(0.0, raw_pred), 2)
    risk_level = _classify_risk(predicted_days)

    return {
        "predicted_days_delayed": predicted_days,
        "risk_level": risk_level,
        "inputs": input_df.iloc[0].to_dict(),
        "model_type": metadata.get("model_type", "RandomForestRegressor"),
        "model_metrics": metadata.get("metrics", {}),
        "trained_at": metadata.get("trained_at"),
    }
