"""
Regression tests for Task 7 observability:
- Single-line JSON structured logs without leaking secrets or chat content
- GET /health/ready readiness probe (200 healthy, 503 degraded)
- Admin-only GET /metrics in Prometheus exposition format
- infra/uptime-and-alerts.md documentation presence
"""
import io
import json
import logging
from pathlib import Path

from fastapi.testclient import TestClient

import app.main as app_main
from app.config.settings import settings
from app.monitoring import JsonLogFormatter, RequestIdFilter, reset_metrics
from app.security.guard import reset_rate_limits


def test_json_structured_logs_emit_valid_single_line_json_without_secrets(monkeypatch):
    reset_rate_limits()
    reset_metrics()
    monkeypatch.setattr(settings, "app_api_key", "super-secret-raw-key-12345")
    monkeypatch.setattr(settings, "app_admin_keys", "")

    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        client = TestClient(app_main.app)
        res_ok = client.get(
            "/tools",
            headers={
                "Authorization": "Bearer super-secret-raw-key-12345",
                "X-Request-ID": "trace-json-001",
            },
        )
        assert res_ok.status_code == 200

        res_chat = client.post(
            "/chat",
            json={"message": "TOP_SECRET_CHAT_PAYLOAD_XYZ"},
            headers={"Authorization": "Bearer super-secret-raw-key-12345"},
        )
        assert res_chat.status_code == 200

        res_bad = client.get("/tools", headers={"Authorization": "Bearer wrong-key-999"})
        assert res_bad.status_code == 401
    finally:
        root.removeHandler(handler)

    lines = [line for line in buf.getvalue().splitlines() if line.strip()]
    assert lines, "Expected JSON log lines to be emitted"

    parsed = [json.loads(line) for line in lines]
    access_logs = [entry for entry in parsed if entry.get("route") == "/tools" and entry.get("status") == 200]
    assert access_logs, "Expected access log entry for GET /tools"
    sample = access_logs[0]
    assert sample["timestamp"].endswith("Z")
    assert sample["request_id"] == "trace-json-001"
    assert sample["key_id"].startswith("env:")
    assert sample["duration_ms"] is not None

    full_log_text = buf.getvalue()
    assert "super-secret-raw-key-12345" not in full_log_text
    assert "wrong-key-999" not in full_log_text
    assert "TOP_SECRET_CHAT_PAYLOAD_XYZ" not in full_log_text


def test_health_ready_returns_200_and_503_on_dependency_failure(monkeypatch):
    client = TestClient(app_main.app)

    ok_res = client.get("/health/ready")
    assert ok_res.status_code == 200
    assert ok_res.json() == {"status": "ready", "database": "ok", "vector_store": "ok"}

    monkeypatch.setattr(app_main, "check_db_health", lambda: False)
    db_fail = client.get("/health/ready")
    assert db_fail.status_code == 503
    assert db_fail.json()["status"] == "not_ready"
    assert db_fail.json()["database"] == "unavailable"


def test_metrics_requires_admin_and_outputs_prometheus_format(monkeypatch):
    reset_rate_limits()
    reset_metrics()
    monkeypatch.setattr(settings, "app_api_key", "admin-key-9999,user-key-8888")
    monkeypatch.setattr(settings, "app_admin_keys", "admin-key-9999")

    client = TestClient(app_main.app)

    # Generate normal traffic + a 404 error
    assert client.get("/health").status_code == 200
    assert client.get("/nonexistent-probe").status_code == 404

    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer user-key-8888"}).status_code == 403

    res = client.get("/metrics", headers={"Authorization": "Bearer admin-key-9999"})
    assert res.status_code == 200
    assert "text/plain" in res.headers["content-type"]
    text = res.text
    assert "app_http_requests_total" in text
    assert 'route="/health"' in text
    assert "app_http_errors_total" in text
    assert 'status_class="4xx"' in text
    assert "app_http_request_duration_seconds_sum" in text
    assert "app_http_request_duration_seconds_count" in text
    assert "app_active_sessions" in text


def test_uptime_and_alerts_guide_present():
    guide = Path("infra/uptime-and-alerts.md")
    assert guide.exists()
    content = guide.read_text(encoding="utf-8")
    assert "/health/ready" in content
    assert "UptimeRobot" in content
    assert "/metrics" in content
