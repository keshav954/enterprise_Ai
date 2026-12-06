"""
Regression tests for per-key daily request budgets (DEFAULT_DAILY_REQUESTS),
per-key SQLite overrides, GET /usage, and admin all-keys usage view.
"""
from fastapi.testclient import TestClient

from app.config.settings import settings
from app.main import app
from app.memory import memory_service
from app.security.guard import reset_rate_limits


def _setup_isolated_usage_env(monkeypatch, tmp_path, default_daily: int = 3):
    reset_rate_limits()
    memory_service.set_db_path(tmp_path / "usage_test.db")
    monkeypatch.setattr(settings, "rate_limit_per_min", 0)
    monkeypatch.setattr(settings, "rate_limit_heavy_per_min", 0)
    monkeypatch.setattr(settings, "default_daily_requests", default_daily)
    monkeypatch.setattr(settings, "app_api_key", "")
    monkeypatch.setattr(settings, "app_admin_keys", "")
    monkeypatch.setattr(settings, "api_auth_token", "")


def test_default_daily_budget_blocks_with_429_and_reports_usage(monkeypatch, tmp_path):
    _setup_isolated_usage_env(monkeypatch, tmp_path, default_daily=3)
    client = TestClient(app)

    for i in range(3):
        resp = client.get("/sessions")
        assert resp.status_code == 200, f"Call {i + 1} failed: {resp.text}"

    blocked = client.get("/sessions")
    assert blocked.status_code == 429
    assert "Daily request limit exceeded" in blocked.json()["detail"]
    assert int(blocked.headers["Retry-After"]) >= 1

    # Checking /usage remains available so caller/dashboard can see exhausted quota
    usage = client.get("/usage")
    assert usage.status_code == 200
    data = usage.json()
    assert data["used"] == 3
    assert data["daily_limit"] == 3
    assert data["remaining"] == 0
    assert data["unlimited"] is False


def test_per_key_override_and_admin_all_keys_view(monkeypatch, tmp_path):
    _setup_isolated_usage_env(monkeypatch, tmp_path, default_daily=10)
    admin_rec = memory_service.create_api_key_record("ops-admin", is_admin=True, daily_request_limit=5)
    user_rec = memory_service.create_api_key_record("tight-user", is_admin=False, daily_request_limit=2)
    admin_headers = {"Authorization": f"Bearer {admin_rec['api_key']}"}
    user_headers = {"Authorization": f"Bearer {user_rec['api_key']}"}

    client = TestClient(app)

    assert client.get("/tools", headers=user_headers).status_code == 200
    assert client.get("/sessions", headers=user_headers).status_code == 200
    # 3rd request for tight-user exceeds its per-key override (2) even though global default is 10
    capped = client.get("/tools", headers=user_headers)
    assert capped.status_code == 429

    # Non-admin sees only own usage; cannot view all keys
    own = client.get("/usage", headers=user_headers)
    assert own.status_code == 200
    own_data = own.json()
    assert own_data["key_name"] == "tight-user"
    assert own_data["used"] == 2
    assert own_data["daily_limit"] == 2
    assert own_data["remaining"] == 0
    assert "keys" not in own_data

    assert client.get("/usage?all=true", headers=user_headers).status_code == 403
    assert client.get("/usage/all", headers=user_headers).status_code == 403

    # Admin key is independent and still succeeds
    assert client.get("/sessions", headers=admin_headers).status_code == 200
    all_view = client.get("/usage/all", headers=admin_headers)
    assert all_view.status_code == 200
    all_payload = all_view.json()
    assert all_payload["default_daily_limit"] == 10
    names = {item["key_name"]: item for item in all_payload["keys"]}
    assert names["tight-user"]["used"] == 2
    assert names["tight-user"]["daily_limit"] == 2
    assert names["ops-admin"]["used"] == 1
    assert names["ops-admin"]["daily_limit"] == 5

    # Ensure raw secret API keys never leak in usage responses
    raw_dump = all_view.text
    assert admin_rec["api_key"] not in raw_dump
    assert user_rec["api_key"] not in raw_dump


def test_zero_daily_limit_means_unlimited(monkeypatch, tmp_path):
    _setup_isolated_usage_env(monkeypatch, tmp_path, default_daily=0)
    client = TestClient(app)

    for _ in range(5):
        assert client.get("/tools").status_code == 200

    usage = client.get("/usage")
    assert usage.status_code == 200
    data = usage.json()
    assert data["used"] == 5
    assert data["daily_limit"] == 0
    assert data["remaining"] is None
    assert data["unlimited"] is True
