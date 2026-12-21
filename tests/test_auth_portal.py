"""Tests for the Sign In & Sign Up Portal backend routes, security, isolation, and Excel tracking."""

from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config.settings import settings
from app.main import app
from app.memory import memory_service
from app.security import guard
from app.services import user_excel_service
from app.tools import workspace_tools


def _setup_isolated_env(monkeypatch, tmp_path: Path, app_api_key: str = ""):
    db_file = tmp_path / "portal_test.db"
    ws_dir = tmp_path / "workspace"
    ws_dir.mkdir(parents=True, exist_ok=True)
    excel_file = tmp_path / "users_activity.xlsx"

    monkeypatch.setattr(memory_service, "_current_db_path", db_file)
    memory_service.init_db()
    monkeypatch.setattr(workspace_tools, "WORKSPACE_DIR", ws_dir)
    monkeypatch.setattr(settings, "app_api_key", app_api_key)
    monkeypatch.setattr(settings, "app_admin_keys", "")
    monkeypatch.setattr(settings, "api_auth_token", "")
    monkeypatch.setattr(settings, "users_excel_path", str(excel_file))
    monkeypatch.setattr(settings, "allow_public_signup", True)
    monkeypatch.setattr(settings, "rate_limit_per_min", 30)
    monkeypatch.setattr(settings, "rate_limit_heavy_per_min", 20)
    guard.reset_rate_limits()
    return db_file, ws_dir, excel_file


def test_portal_pages_serve_html_with_strict_csp(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path)
    with TestClient(app) as client:
        for path in ("/portal", "/login", "/signup"):
            res = client.get(path)
            assert res.status_code == 200
            assert "Sign In" in res.text
            assert "Create Account" in res.text
            assert "script-src 'self'" in res.headers.get("Content-Security-Policy", "")


def test_signup_signin_logout_and_tenant_persistence(monkeypatch, tmp_path):
    _, _, excel_file = _setup_isolated_env(
        monkeypatch,
        tmp_path,
        app_api_key="enterprise-portal-master-key-12345",
    )

    with TestClient(app) as client:
        # 1. Sign up two independent users
        res_a = client.post(
            "/auth/signup",
            json={
                "full_name": "Alice Analyst",
                "email": "Alice@Company.com",
                "password": "StrongPassword!123",
            },
        )
        assert res_a.status_code == 201
        data_a = res_a.json()
        token_a = data_a["access_token"]
        assert token_a.startswith("eai_usr_")
        assert data_a["user"]["email"] == "alice@company.com"
        assert data_a["user"]["is_admin"] is False
        assert "tenant_hash" not in data_a["user"]
        assert "password_hash" not in data_a["user"]

        # Duplicate email fails cleanly with 409 Conflict
        dup = client.post(
            "/auth/signup",
            json={
                "full_name": "Alice Copy",
                "email": "alice@company.com",
                "password": "AnotherPassword!123",
            },
        )
        assert dup.status_code == 409

        res_b = client.post(
            "/auth/signup",
            json={
                "full_name": "Bob Builder",
                "email": "bob@company.com",
                "password": "StrongPassword!456",
            },
        )
        assert res_b.status_code == 201
        token_b = res_b.json()["access_token"]

        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        # 2. Auth status reports portal user identity & non-admin role
        st_a = client.get("/auth/status", headers=headers_a)
        assert st_a.status_code == 200
        st_json = st_a.json()
        assert st_json["authenticated"] is True
        assert st_json["is_admin"] is False
        assert st_json["auth_method"] == "user"
        assert st_json["user"]["email"] == "alice@company.com"

        # Non-admin portal user cannot hit admin rebuild
        assert client.post("/knowledge-base/rebuild", headers=headers_a).status_code == 403

        # 3. Chat & session isolation between Alice and Bob
        chat_a = client.post("/chat", json={"session_id": "alice-sess-1", "message": "Hello"}, headers=headers_a)
        assert chat_a.status_code == 200

        assert client.get("/sessions", headers=headers_a).json()["session_ids"] == ["alice-sess-1"]
        assert client.get("/sessions", headers=headers_b).json()["session_ids"] == []
        assert client.get("/sessions/alice-sess-1/history", headers=headers_b).status_code == 404

        # 4. Sign out revokes current token immediately
        out_res = client.post("/auth/logout", headers=headers_a)
        assert out_res.status_code == 200
        assert out_res.json()["signed_out"] is True
        assert client.get("/sessions", headers=headers_a).status_code == 401

        # 5. Sign back in preserves Alice's persistent tenant_hash -> keeps sessions!
        in_res = client.post(
            "/auth/signin",
            json={"email": "ALICE@company.com", "password": "StrongPassword!123"},
        )
        assert in_res.status_code == 200
        new_token_a = in_res.json()["access_token"]
        assert new_token_a != token_a
        new_headers_a = {"Authorization": f"Bearer {new_token_a}"}
        assert client.get("/sessions", headers=new_headers_a).json()["session_ids"] == ["alice-sess-1"]

        # 6. Verify both users were written to Excel Users sheet
        excel_path = user_excel_service.get_users_excel_path()
        assert excel_path == excel_file
        assert excel_path.exists()
        wb = load_workbook(excel_path)
        users_sheet = wb["Users"]
        names = [row[2] for row in users_sheet.iter_rows(min_row=2, values_only=True)]
        assert any("Alice Analyst" in str(n) for n in names)
        assert any("Bob Builder" in str(n) for n in names)
        wb.close()

        # 7. Admin deleting Alice's privacy data via DELETE /privacy/data also deletes her portal account
        admin_hdr = {"Authorization": "Bearer enterprise-portal-master-key-12345"}
        sess_lookup = client.get("/privacy/my-chats/export", headers=new_headers_a)
        assert sess_lookup.status_code == 200
        assert "alice-sess-1" in str(sess_lookup.json())

        alice_hash = memory_service.authenticate_user_account("alice@company.com", "StrongPassword!123")["user"]["tenant_hash"]
        res_del = client.delete(f"/privacy/data?key_hash={alice_hash}", headers=admin_hdr)
        assert res_del.status_code == 200
        assert (
            client.post(
                "/auth/signin",
                json={"email": "alice@company.com", "password": "StrongPassword!123"},
            ).status_code
            == 401
        )


def test_signin_bruteforce_protection_and_disabled_public_signup(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path, app_api_key="master-key-bruteforce-12345")
    monkeypatch.setattr(settings, "rate_limit_per_min", 3)

    with TestClient(app) as client:
        assert (
            client.post(
                "/auth/signup",
                json={
                    "full_name": "Rate User",
                    "email": "rate@company.com",
                    "password": "ValidPassword!123",
                },
            ).status_code
            == 201
        )

        # Bad credentials return generic 401 then trigger 429 throttle
        guard.reset_rate_limits()
        for _ in range(3):
            bad = client.post("/auth/signin", json={"email": "rate@company.com", "password": "wrong"})
            assert bad.status_code == 401
            assert bad.json()["detail"] == "Invalid email or password."

        blocked = client.post("/auth/signin", json={"email": "rate@company.com", "password": "wrong"})
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers

        # Disabling public signup rejects new registrations with 403
        guard.reset_rate_limits()
        monkeypatch.setattr(settings, "allow_public_signup", False)
        denied = client.post(
            "/auth/signup",
            json={
                "full_name": "Blocked User",
                "email": "blocked@company.com",
                "password": "ValidPassword!123",
            },
        )
        assert denied.status_code == 403


def test_portal_works_in_open_development_mode_without_app_api_key(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path, app_api_key="")

    with TestClient(app) as client:
        up = client.post(
            "/auth/signup",
            json={
                "full_name": "Dev User",
                "email": "dev@company.com",
                "password": "DevPassword!123",
            },
        )
        assert up.status_code == 201
        token = up.json()["access_token"]

        st = client.get("/auth/status", headers={"Authorization": f"Bearer {token}"})
        assert st.status_code == 200
        assert st.json()["auth_method"] == "user"
        assert st.json()["user"]["email"] == "dev@company.com"

        # Signing out revokes the portal session token cleanly even in open dev mode
        assert client.post("/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        assert client.get("/tools", headers={"Authorization": f"Bearer {token}"}).status_code == 401
