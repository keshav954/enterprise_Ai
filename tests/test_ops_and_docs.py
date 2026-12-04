"""
Regression tests for Stage 4: Docker/Compose hygiene, CI config, run.py, scripts, and docs.
"""
from pathlib import Path

import run

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_dockerignore_excludes_runtime_state():
    dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for required in ("*.sqlite3", "data/vectors/", "knowledge_base/*", "workspace/*", "reports/*"):
        assert required in dockerignore
    assert "!knowledge_base/.gitkeep" in dockerignore


def test_env_example_and_scripts_consistent():
    env_ex = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "your_gemini_api_key_here" not in env_ex
    assert "APP_ADMIN_KEYS=" in env_ex
    assert "RATE_LIMIT_HEAVY_PER_MIN=" in env_ex
    assert "MAX_SESSIONS=" in env_ex

    check_script = (PROJECT_ROOT / "scripts" / "check_gemini_connection.py").read_text(encoding="utf-8")
    assert "gemini-flash-latest" not in check_script
    assert "settings.gemini_model" in check_script


def test_run_py_loads_port_from_dotenv(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PORT", raising=False)
    (tmp_path / ".env").write_text("PORT=9123\nDEBUG=true\n", encoding="utf-8")
    args = run.parse_args([])
    assert args.port == 9123
    assert args.reload is True


def test_ci_installs_playwright_and_cpu_torch():
    ci_text = (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "playwright install chromium" in ci_text
    assert "download.pytorch.org/whl/cpu" in ci_text
    assert 'if [ "$healthy" != "true" ]' in ci_text
