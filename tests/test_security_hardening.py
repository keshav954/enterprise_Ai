"""
Regression tests for Stage 1 security, auth, tenant isolation, approval gating,
and rate limiting fixes.
"""
import hashlib
import io
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings, settings
from app.main import app, validate_startup_security
from app.memory import memory_service
from app.rag import document_loader
from app.rag.rag_service import compare_documents
from app.security.guard import (
    _rate_limits,
    current_admin_status,
    reset_rate_limits,
    set_current_admin,
)
from app.tools import data_tools
from app.tools.company_tools import TOOLS
from app.tools.search_tools import search_text_in_workspace, search_workspace_files
from app.tools.workflow_tools import (
    _WORKFLOWS,
    approve_task_step,
    create_task_plan,
    request_task_approval,
    verify_task_result,
)
from app.tools.workspace_tools import (
    copy_workspace_item,
    delete_workspace_file,
    delete_workspace_folder,
    get_workspace_dir,
    in_agent_execution,
    read_workspace_file,
    set_agent_execution,
    set_current_key_hash,
    write_workspace_file,
)

client = TestClient(app)

ADMIN_KEY = "separate-admin-key-12345678901234"
USER_A_KEY = "user-alpha-key-12345678901234567"
USER_B_KEY = "user-beta-key-123456789012345678"


@pytest.fixture(autouse=True)
def _reset_auth_and_limits(monkeypatch):
    reset_rate_limits()
    admin_tok = set_current_admin(False)
    _WORKFLOWS.clear()
    yield
    current_admin_status.reset(admin_tok)
    reset_rate_limits()
    _WORKFLOWS.clear()


def test_separate_admin_keys_and_http_contextvar_propagation(monkeypatch):
    """
    Separate APP_ADMIN_KEYS (not listed in APP_API_KEY) must authenticate with HTTP 200
    and propagate admin ContextVar through FastAPI dependencies into route handlers.
    """
    monkeypatch.setattr(settings, "env", "development")
    monkeypatch.setattr(settings, "app_api_key", USER_A_KEY)
    monkeypatch.setattr(settings, "app_admin_keys", ADMIN_KEY)
    monkeypatch.setattr(settings, "rate_limit_per_min", 30)
    monkeypatch.setattr(settings, "rate_limit_heavy_per_min", 10)

    admin_hdr = {"Authorization": f"Bearer {ADMIN_KEY}"}
    user_hdr = {"Authorization": f"Bearer {USER_A_KEY}"}

    # Explicitly clear admin ContextVar prior to request
    set_current_admin(False)

    res_rebuild = client.post("/knowledge-base/rebuild", headers=admin_hdr)
    assert res_rebuild.status_code == 200
    assert "Access Denied" not in res_rebuild.json()["message"]

    res_upload = client.post(
        "/knowledge-base/upload?overwrite=true",
        headers=admin_hdr,
        files={"file": ("admin_note.md", io.BytesIO(b"# Admin Note\nVerified."), "text/markdown")},
    )
    assert res_upload.status_code == 200
    assert "Access Denied" not in res_upload.json()["message"]

    with patch("subprocess.run") as mock_run:
        mock_proc = MagicMock(returncode=0, stdout="1 passed", stderr="")
        mock_run.return_value = mock_proc
        res_tests = client.post("/workflows/run-tests", json={"test_target": "tests/"}, headers=admin_hdr)
        assert res_tests.status_code == 200
        assert "Access Denied" not in res_tests.json()["result"]

    # Regular user still blocked with 403
    assert client.post("/knowledge-base/rebuild", headers=user_hdr).status_code == 403
    # Unknown key blocked with 401
    assert client.post("/knowledge-base/rebuild", headers={"Authorization": "Bearer wrong-key"}).status_code == 401


def test_env_whitespace_normalized_in_production_validation():
    s = Settings(_env_file=None, ENV="production ", APP_API_KEY="short", GEMINI_API_KEY="")
    with pytest.raises(RuntimeError, match="24 characters"):
        validate_startup_security(s)


def test_reports_and_charts_traversal_isolation_and_csp(monkeypatch):
    """
    Report/chart generation must sanitize names against traversal, partition outputs per tenant,
    return 404 on directory names (/analytics/reports/charts), and sandbox HTML charts.
    """
    monkeypatch.setattr(settings, "app_api_key", f"{USER_A_KEY},{USER_B_KEY}")
    monkeypatch.setattr(settings, "app_admin_keys", "")

    hash_a = hashlib.sha256(USER_A_KEY.encode()).hexdigest()
    set_current_key_hash(hash_a)
    data_tools.generate_analysis_report("monthly_sales.csv", "../../evil/Secret Report", "Findings OK")
    # Also verify fixtures data present in dev_default or copy monthly_sales to tenant A workspace
    ws_a = get_workspace_dir()
    src_csv = data_tools._resolve_data_path("monthly_sales.csv")
    assert src_csv is not None
    (ws_a / "monthly_sales.csv").write_bytes(src_csv.read_bytes())

    chart_res = data_tools.create_data_chart(
        "monthly_sales.csv",
        x_column="Product_Name",
        y_column="Revenue",
        chart_type="bar",
        title="Safe Chart",
    )
    assert "Successfully generated" in chart_res
    assert "Unsupported chart_type" in data_tools.create_data_chart(
        "monthly_sales.csv", "Product_Name", "Revenue", chart_type="../../bad"
    )

    reports_a = list(data_tools.get_reports_dir().glob("*.md"))
    charts_a = list(data_tools.get_charts_dir().glob("*.html"))
    assert len(reports_a) == 1
    assert reports_a[0].resolve().is_relative_to(data_tools.REPORTS_DIR.resolve())
    assert len(charts_a) == 1

    hdr_a = {"Authorization": f"Bearer {USER_A_KEY}"}
    hdr_b = {"Authorization": f"Bearer {USER_B_KEY}"}

    # Tenant A sees its report & chart
    list_a = client.get("/analytics/reports", headers=hdr_a).json()
    assert list_a["total_reports"] == 1
    assert list_a["total_charts"] == 1
    chart_name = list_a["charts"][0]["name"]

    chart_resp = client.get(f"/analytics/charts/{chart_name}", headers=hdr_a)
    assert chart_resp.status_code == 200
    assert "sandbox" in chart_resp.headers.get("Content-Security-Policy", "")

    # Tenant B cannot list or fetch Tenant A's artifacts
    list_b = client.get("/analytics/reports", headers=hdr_b).json()
    assert list_b["total_reports"] == 0
    assert list_b["total_charts"] == 0
    assert client.get(f"/analytics/reports/{list_a['reports'][0]['name']}", headers=hdr_b).status_code == 404
    assert client.get(f"/analytics/charts/{chart_name}", headers=hdr_b).status_code == 404

    # Directory name must return 404, not 500
    assert client.get("/analytics/reports/charts", headers=hdr_a).status_code == 404


def test_compare_documents_and_case_insensitive_sensitive_files():
    assert "not found" in compare_documents("../.env", "../README.md")

    ws = get_workspace_dir()
    (ws / "SECRETS.JSON").write_text('{"token":"abc"}', encoding="utf-8")
    (ws / ".ENV").write_text("SECRET=1", encoding="utf-8")
    assert read_workspace_file(".ENV") == "Access Denied."
    assert read_workspace_file("SECRETS.JSON") == "Access Denied."
    assert "SECRETS.JSON" not in search_workspace_files("SECRETS")
    assert "SECRET=1" not in search_text_in_workspace("SECRET")

    # Symlink dir copy refusal when symlinks can be created
    secret_target = ws.parent / "outside_secret.txt"
    secret_target.write_text("top-secret", encoding="utf-8")
    sym_dir = ws / "sym_folder"
    sym_dir.mkdir(exist_ok=True)
    try:
        os.symlink(secret_target, sym_dir / "leak.txt")
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation requires elevated privileges on this OS")

    assert copy_workspace_item("sym_folder", "copied_folder") == "Access Denied."
    assert not (ws / "copied_folder" / "leak.txt").exists()


def test_human_approval_enforced_for_agent_deletes_and_verify():
    tool_names = [t.__name__ for t in TOOLS]
    assert "approve_task_step" not in tool_names

    set_current_key_hash("agent_approval_test_hash")
    write_workspace_file("temp_delete.txt", "data")

    # During agent tool execution without human approval, delete is blocked
    tok = set_agent_execution(True)
    try:
        blocked = delete_workspace_file("temp_delete.txt")
        assert "Approval Required" in blocked
        assert (Path(get_workspace_dir()) / "temp_delete.txt").exists()
        assert "Approval Required" in delete_workspace_folder("nonexistent_dir")
    finally:
        in_agent_execution.reset(tok)

    # Rejection blocks verification
    plan = create_task_plan("Delete obsolete file")
    request_task_approval(plan.task_id, "Delete temp_delete.txt")
    assert "Cannot verify" in verify_task_result(plan.task_id, "done")
    approve_task_step(plan.task_id, approved=False)
    assert "Cannot verify" in verify_task_result(plan.task_id, "done")

    # Approval unlocks agent deletion and verification
    approve_task_step(plan.task_id, approved=True)
    tok = set_agent_execution(True)
    try:
        assert "Successfully deleted" in delete_workspace_file("temp_delete.txt")
    finally:
        in_agent_execution.reset(tok)
    assert "Workflow Verified" in verify_task_result(plan.task_id, "deleted")


def test_memory_service_fails_closed_on_empty_key_hash():
    with pytest.raises(ValueError):
        memory_service.save_message("sess-x", "user", "hi", key_hash="")
    assert memory_service.get_history("sess-x", key_hash="") is None
    assert memory_service.clear_history("sess-x", key_hash="") is False
    assert memory_service.get_stored_sessions(key_hash="") == []


def test_rate_limit_zero_disables_and_rejected_heavy_does_not_burn_regular(monkeypatch):
    s = Settings(_env_file=None, RATE_LIMIT_PER_MIN=0, GEMINI_API_KEY="")
    assert s.effective_rate_limit == 0

    monkeypatch.setattr(settings, "env", "development")
    monkeypatch.setattr(settings, "app_api_key", USER_A_KEY)
    monkeypatch.setattr(settings, "app_admin_keys", USER_A_KEY)
    monkeypatch.setattr(settings, "rate_limit_per_min", 2)
    monkeypatch.setattr(settings, "rate_limit_heavy_per_min", 1)
    reset_rate_limits()

    hdr = {"Authorization": f"Bearer {USER_A_KEY}"}
    test_file = document_loader.KNOWLEDGE_BASE_DIR / "quota_test.md"
    try:
        # 1st heavy succeeds (burns 1 heavy, 1 regular)
        r1 = client.post(
            "/knowledge-base/upload?overwrite=true",
            headers=hdr,
            files={"file": ("quota_test.md", io.BytesIO(b"A"), "text/markdown")},
        )
        assert r1.status_code == 200
        # 2nd heavy rejected by heavy limit -> must NOT burn remaining 1 regular quota
        r2 = client.post(
            "/knowledge-base/upload?overwrite=true",
            headers=hdr,
            files={"file": ("quota_test.md", io.BytesIO(b"B"), "text/markdown")},
        )
        assert r2.status_code == 429

        # Regular GET /knowledge-base/stats still has 1 remaining regular slot
        assert client.get("/knowledge-base/stats", headers=hdr).status_code == 200
        # Next GET /knowledge-base/stats exceeds regular limit of 2 -> 429
        assert client.get("/knowledge-base/stats", headers=hdr).status_code == 429
        assert len(_rate_limits) >= 1
    finally:
        if test_file.exists():
            test_file.unlink()


def test_single_use_approval_and_verified_lock_and_hidden_dir_guards(monkeypatch):
    from app.tools.workflow_tools import has_active_human_approval
    from app.tools.workspace_tools import (
        count_workspace_files,
        list_workspace_files,
        rename_workspace_item,
        workspace_summary,
        workspace_tree,
    )

    set_current_key_hash("single_use_hash")
    write_workspace_file("f_a.txt", "one")
    write_workspace_file("f_b.txt", "two")

    plan = create_task_plan("Delete one file safely")
    request_task_approval(plan.task_id, "Delete f_a.txt")
    approve_task_step(plan.task_id, approved=True)

    # First delete succeeds and consumes single-use delete grant
    tok = set_agent_execution(True)
    try:
        assert "Successfully deleted" in delete_workspace_file("f_a.txt")
        # Second delete without fresh approval must be blocked
        assert "Approval Required" in delete_workspace_file("f_b.txt")
    finally:
        in_agent_execution.reset(tok)

    # Verify workflow locks it; approve_task_step cannot reopen verified workflow
    assert "Workflow Verified" in verify_task_result(plan.task_id, "verified")
    assert "already verified" in approve_task_step(plan.task_id, approved=True)
    assert has_active_human_approval("single_use_hash") is False

    # Hidden directory, secrets.json listing, trailing dot/ADS, and rename overwrite checks
    ws = get_workspace_dir()
    (ws / "secrets.json").write_text("{}", encoding="utf-8")
    hidden_dir = ws / ".hidden_cfg"
    hidden_dir.mkdir(exist_ok=True)
    (hidden_dir / "secret.txt").write_text("leak-candidate", encoding="utf-8")

    assert "secrets.json" not in list_workspace_files()
    assert "secret.txt" not in workspace_tree()
    assert "secret.txt" not in search_workspace_files("secret")
    assert "leak-candidate" not in search_text_in_workspace("leak-candidate")
    assert "Files: 1" in workspace_summary()
    assert count_workspace_files() == {"files": 1, "folders": 0}
    assert read_workspace_file("secrets.json.") == "Access Denied."
    assert read_workspace_file("secrets.json::$DATA") == "Access Denied."

    write_workspace_file("existing_dest.txt", "keep")
    assert "Destination already exists" in rename_workspace_item("f_b.txt", "existing_dest.txt")
    assert "not found" in compare_documents("bad.exe", "company_handbook.md")

    # Case-insensitive "bearer " header check
    monkeypatch.setattr(settings, "app_api_key", USER_A_KEY)
    assert client.get("/tools", headers={"Authorization": f"bearer {USER_A_KEY}"}).status_code == 200

