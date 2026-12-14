"""
Tests for the Enterprise Task Delay Prediction ML pipeline, tools, and REST routes.
Isolated against tmp_path so tests never fail on or overwrite local data/models/.
"""
from fastapi.testclient import TestClient

from app.config.settings import settings
from app.main import app
from app.security.guard import reset_rate_limits
from app.services import ml_service
from app.tools.data_tools import get_ml_model_status, predict_task_delay
from scripts.generate_sample_dataset import generate_operations_history

client = TestClient(app)


def _isolate_ml_dir(monkeypatch, tmp_path):
    reset_rate_limits()
    model_dir = tmp_path / "models"
    monkeypatch.setattr(ml_service, "MODEL_DIR", model_dir)
    monkeypatch.setattr(ml_service, "KAGGLE_DATASET_PATH", tmp_path / "no_kaggle.csv")
    monkeypatch.setattr(ml_service, "_cached_bundle", None)
    monkeypatch.setattr(ml_service, "_cached_mtime", None)
    return model_dir


def test_sample_dataset_exists_and_valid():
    assert ml_service.DEFAULT_DATASET_PATH.exists()
    df = generate_operations_history(n_rows=100, seed=7)
    assert len(df) == 100
    for col in ml_service.ALL_FEATURES + [ml_service.DEFAULT_TARGET]:
        assert col in df.columns


def test_ml_model_untrained_behavior(monkeypatch, tmp_path):
    _isolate_ml_dir(monkeypatch, tmp_path)
    info = ml_service.get_model_info()
    assert info["trained"] is False
    status_str = get_ml_model_status()
    assert "not trained yet" in status_str
    pred_str = predict_task_delay("Engineering", "High", 15000)
    assert "No trained task delay model found" in pred_str


def test_train_and_predict_end_to_end(monkeypatch, tmp_path):
    _isolate_ml_dir(monkeypatch, tmp_path)
    res = ml_service.train_delay_model()
    assert res["status"] == "success"
    assert res["dataset_rows"] == 1200
    assert res["metrics"]["cv_r2_mean"] > 0.4
    assert res["metrics"]["test_r2"] > 0.4
    assert res["metrics"]["test_mae"] < 3.0

    info = ml_service.get_model_info()
    assert info["trained"] is True
    assert info["metrics"]["test_r2"] == res["metrics"]["test_r2"]

    pred = ml_service.predict_delay(
        department="Security",
        priority="Critical",
        budget=40000,
        estimated_hours=180,
        team_size=2,
        dependencies_count=5,
        complexity_score=9.0,
        completion_pct=10.0,
    )
    assert pred["predicted_days_delayed"] >= 0.0
    assert pred["risk_level"] in ("Low", "Moderate", "High")

    tool_status = get_ml_model_status()
    assert "Predictive ML Model Status" in tool_status
    tool_pred = predict_task_delay("Engineering", "High", 15000, estimated_hours=120, dependencies_count=3)
    assert "Task Delay Prediction" in tool_pred
    assert "Schedule Risk Level" in tool_pred


def test_analytics_ml_routes_auth_and_flow(monkeypatch, tmp_path):
    _isolate_ml_dir(monkeypatch, tmp_path)
    admin_key = "admin-ml-key-1234567890123456"
    user_key = "user-ml-key-12345678901234567"
    monkeypatch.setattr(settings, "app_api_key", f"{admin_key},{user_key}")
    monkeypatch.setattr(settings, "app_admin_keys", admin_key)
    monkeypatch.setattr(settings, "rate_limit_per_min", 0)
    monkeypatch.setattr(settings, "rate_limit_heavy_per_min", 0)

    admin_headers = {"Authorization": f"Bearer {admin_key}"}
    user_headers = {"Authorization": f"Bearer {user_key}"}

    # 1. Untrained model-info and predict-delay behavior
    res_info = client.get("/analytics/model-info", headers=user_headers)
    assert res_info.status_code == 200
    assert res_info.json()["trained"] is False

    res_pred_untrained = client.post(
        "/analytics/predict-delay",
        headers=user_headers,
        json={"department": "Engineering", "priority": "High", "budget": 12000},
    )
    assert res_pred_untrained.status_code == 400

    # 2. Non-admin cannot trigger training
    res_train_forbidden = client.post("/analytics/train", headers=user_headers, json={})
    assert res_train_forbidden.status_code == 403

    # 3. Admin trains model cleanly
    res_train = client.post("/analytics/train", headers=admin_headers, json={})
    assert res_train.status_code == 200
    assert res_train.json()["status"] == "success"

    # 4. Authenticated user can now predict
    res_pred = client.post(
        "/analytics/predict-delay",
        headers=user_headers,
        json={
            "department": "Operations",
            "priority": "Critical",
            "budget": 35000,
            "estimated_hours": 140,
            "team_size": 3,
            "dependencies_count": 4,
            "complexity_score": 8.0,
            "completion_pct": 25.0,
        },
    )
    assert res_pred.status_code == 200
    data = res_pred.json()
    assert data["predicted_days_delayed"] >= 0.0
    assert data["risk_level"] in ("Low", "Moderate", "High")


def test_ensure_default_model_trained_and_shared_across_users(monkeypatch, tmp_path):
    from app.tools.workspace_tools import set_current_key_hash

    _isolate_ml_dir(monkeypatch, tmp_path)

    # Fresh environment without any prebuilt .joblib auto-trains cleanly from default dataset
    first = ml_service.ensure_default_model_trained()
    assert first["status"] == "success"
    assert first["dataset_rows"] == 1200

    # Subsequent startups skip retraining quickly
    second = ml_service.ensure_default_model_trained()
    assert second["status"] == "already_trained"
    assert second["trained"] is True

    # Multiple non-admin callers can all use the shared trained model for their work
    key_a = "teammate-alpha-key-1234567890"
    key_b = "teammate-beta-key-12345678901"
    monkeypatch.setattr(settings, "app_api_key", f"admin-boss-12345678901234,{key_a},{key_b}")
    monkeypatch.setattr(settings, "app_admin_keys", "admin-boss-12345678901234")
    monkeypatch.setattr(settings, "rate_limit_per_min", 0)

    for k in (key_a, key_b):
        hdr = {"Authorization": f"Bearer {k}"}
        assert client.get("/analytics/model-info", headers=hdr).json()["trained"] is True
        pred = client.post(
            "/analytics/predict-delay",
            headers=hdr,
            json={"department": "Engineering", "priority": "High", "budget": 18000},
        )
        assert pred.status_code == 200
        assert pred.json()["predicted_days_delayed"] >= 0.0

    # Agent tool prediction also works across different caller key_hash contexts
    set_current_key_hash("hash_user_a")
    out_a = predict_task_delay("Product", "Medium", 12000)
    set_current_key_hash("hash_user_b")
    out_b = predict_task_delay("Product", "Medium", 12000)
    assert "Task Delay Prediction" in out_a
    assert out_a == out_b
