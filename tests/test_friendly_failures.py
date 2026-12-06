"""
Regression tests for Task 4 friendly failure messages:
- Simulated Gemini API quota exhaustion (429 / RESOURCE_EXHAUSTED)
- Simulated total model failure across primary and fallback models (503 / upstream failures)
- Clear HTTP statuses (429 / 503) and friendly user-facing messages returned on POST /chat
"""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.config.settings import settings
from app.main import app
from app.memory import memory_service
from app.security.guard import reset_rate_limits
from app.services import gemini_service


def _prep_chat_env(monkeypatch, tmp_path):
    reset_rate_limits()
    memory_service.set_db_path(tmp_path / "friendly_fail.db")
    gemini_service.sessions.clear()
    gemini_service.session_owners.clear()
    monkeypatch.setattr(settings, "rate_limit_per_min", 0)
    monkeypatch.setattr(settings, "app_api_key", "")
    monkeypatch.setattr(settings, "app_admin_keys", "")


def test_quota_exceeded_returns_http_429_with_friendly_message(monkeypatch, tmp_path):
    _prep_chat_env(monkeypatch, tmp_path)

    class QuotaChat:
        def send_message(self, _msg):
            raise RuntimeError("429 RESOURCE_EXHAUSTED: free-tier quota exceeded for key SECRET_KEY_LEAK")

    class QuotaClient:
        def __init__(self):
            self.chats = SimpleNamespace(create=lambda **kw: QuotaChat())

    monkeypatch.setattr(gemini_service, "get_gemini_client", lambda: QuotaClient())

    client = TestClient(app)
    res = client.post("/chat", json={"message": "Summarize my policy", "session_id": "quota-http-01"})
    assert res.status_code == 429
    detail = res.json()["detail"]
    assert "Quota Exceeded" in detail
    assert "How to resolve" in detail
    assert "SECRET_KEY_LEAK" not in detail
    assert "An internal server error occurred" not in detail


def test_total_model_failure_returns_http_503_with_friendly_message(monkeypatch, tmp_path):
    _prep_chat_env(monkeypatch, tmp_path)
    tried_models = []

    class BrokenChat:
        def __init__(self, model_name: str):
            self.model_name = model_name

        def send_message(self, _msg):
            if self.model_name == "primary-bad-model":
                raise RuntimeError("503 UNAVAILABLE: overloaded")
            raise ConnectionError("Fallback socket timeout during upstream call")

    class BrokenClient:
        def __init__(self):
            def _create(model, history=None, config=None):
                tried_models.append(model)
                return BrokenChat(model)

            self.chats = SimpleNamespace(create=_create)

    monkeypatch.setattr(settings, "gemini_model", "primary-bad-model")
    monkeypatch.setattr(settings, "gemini_fallback_models", "fallback-a, fallback-b")
    monkeypatch.setattr(gemini_service, "get_gemini_client", lambda: BrokenClient())

    client = TestClient(app)
    res = client.post("/chat", json={"message": "Analyze revenue", "session_id": "total-fail-01"})
    assert tried_models == ["primary-bad-model", "fallback-a", "fallback-b"]
    assert res.status_code == 503
    detail = res.json()["detail"]
    assert "Service Unavailable" in detail
    assert "Every configured Gemini model failed" in detail
    assert "socket timeout" not in detail.lower()
    assert "An internal server error occurred" not in detail


def test_mid_loop_failure_returns_http_503_instead_of_500(monkeypatch, tmp_path):
    _prep_chat_env(monkeypatch, tmp_path)

    class MidLoopFailChat:
        def send_message(self, msg):
            if isinstance(msg, list):
                raise RuntimeError("Upstream 502 bad gateway mid tool execution")
            return SimpleNamespace(
                text=None,
                function_calls=[SimpleNamespace(name="get_company_info", args={})],
            )

    monkeypatch.setattr(
        gemini_service,
        "get_gemini_client",
        lambda: SimpleNamespace(chats=SimpleNamespace(create=lambda **kw: MidLoopFailChat())),
    )

    client = TestClient(app)
    res = client.post("/chat", json={"message": "Who is Enterprise AI Corp?", "session_id": "midloop-fail-01"})
    assert res.status_code == 503
    assert "during tool execution" in res.json()["detail"]
    assert "midloop-fail-01" not in gemini_service.sessions
