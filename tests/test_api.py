from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_home_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"
    assert "available_tools" in data
    assert len(data["available_tools"]) > 0


def test_tools_endpoint():
    response = client.get("/tools")
    assert response.status_code == 200
    data = response.json()
    assert "total_tools" in data
    assert data["total_tools"] == 37
    assert len(data["tools"]) == 37


def test_sessions_endpoint():
    response = client.get("/sessions")
    assert response.status_code == 200
    data = response.json()
    assert "total_sessions" in data
    assert "session_ids" in data


def test_delete_nonexistent_session():
    response = client.delete("/chat/non-existent-session-id-12345")
    assert response.status_code == 404


def test_dashboard_endpoint():
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert "Enterprise AI Employee" in response.text


def test_static_files():
    response = client.get("/static/style.css")
    assert response.status_code == 200
    assert "--bg-dark" in response.text

    response_js = client.get("/static/app.js")
    assert response_js.status_code == 200
    assert "DOMContentLoaded" in response_js.text


def test_health_endpoint(monkeypatch):
    from app.config.settings import settings

    # Unauthenticated and authenticated /health must never act as a key oracle or disclose model/is_admin
    monkeypatch.setattr(settings, "app_api_key", "health-test-secret-key-123456")
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "version" in data
    assert "model" not in data
    assert "is_admin" not in data
    assert "gemini_configured" in data

    auth_response = client.get(
        "/health",
        headers={"Authorization": "Bearer health-test-secret-key-123456"},
    )
    assert auth_response.status_code == 200
    assert "model" not in auth_response.json()
    assert "is_admin" not in auth_response.json()

    # Authenticated /auth/status requires Bearer auth and discloses caller metadata cleanly
    assert client.get("/auth/status").status_code == 401
    status_res = client.get(
        "/auth/status",
        headers={"Authorization": "Bearer health-test-secret-key-123456"},
    )
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert status_data["model"] == settings.gemini_model
    assert status_data["is_admin"] is True
    assert status_data["authenticated"] is True


def test_home_includes_version():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert "version" in data

