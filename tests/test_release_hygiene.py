"""
Regression tests for Task 8 release hygiene:
- Single source of version in pyproject.toml synced with /health, /, and dashboard footer
- Presence and content of CHANGELOG.md, SUPPORT.md, and README Go-live checklist
"""
import tomllib
from pathlib import Path

from fastapi.testclient import TestClient

from app.config.settings import APP_VERSION
from app.main import app


def _pyproject_version() -> str:
    data = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    return data["project"]["version"]


def test_single_source_version_matches_pyproject_across_api_and_ui():
    expected_version = _pyproject_version()
    assert APP_VERSION == expected_version

    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["version"] == expected_version

    root = client.get("/", headers={"Accept": "application/json"})
    assert root.status_code == 200
    assert root.json()["version"] == expected_version

    dashboard_html = Path("app/static/index.html").read_text(encoding="utf-8")
    assert 'id="app-footer-version"' in dashboard_html


def test_release_docs_and_go_live_checklist_present():
    version = _pyproject_version()
    changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")
    assert f"[{version}]" in changelog

    support = Path("SUPPORT.md").read_text(encoding="utf-8")
    assert "[SUPPORT_EMAIL]" in support
    assert "[SUPPORT_URL]" in support

    readme = Path("README.md").read_text(encoding="utf-8")
    assert "## 🚀 Go-live checklist" in readme
    for required_item in (
        "ENV=production",
        "APP_API_KEY",
        "SECURITY_CONTACT",
        "ALLOWED_ORIGINS",
        "HTTPS",
        "restore_db.py",
        "GEMINI_MODEL",
    ):
        assert required_item in readme
