"""
Regression tests for Stage 4: Docker/Compose hygiene, CI config, run.py, scripts, and docs.
"""
from pathlib import Path

import run

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_dockerignore_excludes_runtime_state():
    dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for required in ("*.sqlite3", "data/vectors/", "knowledge_base/*", "workspace/*", "reports/*", "!samples/knowledge_base/*.md"):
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
    monkeypatch.delenv("HOST", raising=False)
    monkeypatch.delenv("DEBUG", raising=False)
    (tmp_path / ".env").write_text(
        "HOST=0.0.0.0 # comment\nPORT=9123 # dev port\nDEBUG=true\nAPP_API_KEY= # blank\n",
        encoding="utf-8",
    )
    assert run.has_configured_api_key(tmp_path / ".env") is False
    args = run.parse_args([])
    assert args.host == "0.0.0.0"
    assert args.port == 9123
    assert args.reload is True


def test_ci_installs_playwright_and_cpu_torch():
    ci_text = (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "playwright install chromium" in ci_text
    assert "download.pytorch.org/whl/cpu" in ci_text
    assert "-r requirements.lock" in ci_text
    assert 'if [ "$healthy" != "true" ]' in ci_text


def test_proxy_launchers_gitignore_and_docs_consistency():
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    procfile = (PROJECT_ROOT / "Procfile").read_text(encoding="utf-8")
    assert "${FORWARDED_ALLOW_IPS:-127.0.0.1}" in dockerfile
    assert "${FORWARDED_ALLOW_IPS:-127.0.0.1}" in procfile
    assert '"--forwarded-allow-ips", "*"' not in dockerfile

    start_sh = (PROJECT_ROOT / "start.sh").read_text(encoding="utf-8")
    start_bat = (PROJECT_ROOT / "start.bat").read_text(encoding="utf-8")
    assert "run.py --port 8000" not in start_sh
    assert "run.py --port 8000" not in start_bat

    gitignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "data/vectors/" in gitignore
    assert "data/models/" in gitignore
    assert "reports/*" in gitignore
    assert "!reports/.gitkeep" in gitignore

    backup_src = (PROJECT_ROOT / "scripts" / "backup_db.py").read_text(encoding="utf-8")
    assert "MEMORY_DB_PATH" in backup_src

    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert "keshav954/enterprise_Ai" in readme
    assert "keshav-sudo" not in readme
    assert "AUDIT.md" not in readme
    assert "approve_task_step" not in readme
    assert "Complete 37-Tool Registry" in readme


def test_nginx_https_docs_and_ci_config():
    nginx_conf = (PROJECT_ROOT / "infra" / "nginx.conf").read_text(encoding="utf-8")
    assert "limit_req zone=api_limit burst=10 nodelay;" in nginx_conf
    assert "client_max_body_size 5M;" in nginx_conf
    assert "set $redirect_to_https 0;" in nginx_conf
    assert "# HTTPS_BLOCK:" in nginx_conf
    assert 'add_header X-Frame-Options "DENY" always;' in nginx_conf
    assert 'add_header Strict-Transport-Security' in nginx_conf

    deploy_md = (PROJECT_ROOT / "infra" / "DEPLOY.md").read_text(encoding="utf-8")
    assert "Turn on HTTPS" in deploy_md
    assert "certbot" in deploy_md
    assert "certbot renew --dry-run" in deploy_md

    ci_yml = (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "nginx -t" in ci_yml
    assert "nginx:1.27-alpine" in ci_yml

