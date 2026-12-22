"""
Browser End-to-End Tests with Playwright.
Tests:
1. Static dashboard loads successfully and DOMPurify sanitization.
2. Home screen loads and calls /health, /tools, /knowledge-base/stats, /workflows/tasks, /sessions.
3. Assistant screen loads, submits task, and calls POST /chat.
4. Approvals screen loads and calls GET /workflows/tasks.
5. Library screen loads and calls GET /knowledge-base/documents.
"""
import json
import os
import socket
import threading
import time
import urllib.request

import pytest

# Test only runs when playwright is available
pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright

from app.main import app


def get_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_server_url():
    import uvicorn

    from app.config.settings import settings

    prev_fake = settings.gemini_fake
    prev_env_fake = os.environ.get("GEMINI_FAKE")
    settings.gemini_fake = True
    os.environ["GEMINI_FAKE"] = "1"

    port = get_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()

    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15.0
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=1) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(0.1)
    else:
        server.should_exit = True
        t.join(timeout=5)
        raise RuntimeError(f"Live test server failed to listen on {url} within 15s")

    try:
        yield url
    finally:
        server.should_exit = True
        t.join(timeout=5)
        settings.gemini_fake = prev_fake
        if prev_env_fake is None:
            os.environ.pop("GEMINI_FAKE", None)
        else:
            os.environ["GEMINI_FAKE"] = prev_env_fake


@pytest.fixture(scope="module")
def browser_context():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            yield context
            browser.close()
        except Exception as e:
            pytest.skip(f"Playwright chromium browser not ready: {e}")


def test_dashboard_static_html_and_dompurify(browser_context, live_server_url):
    """
    Loads dashboard over HTTP with strict CSP ('self'), verifies DOMPurify sanitization,
    self-hosted fonts/assets, and checks zero console/CSP errors at 1440px and 390px viewports.
    """
    from pathlib import Path

    html_text = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert "fonts.googleapis.com" not in html_text
    assert "fonts.gstatic.com" not in html_text
    assert "cdnjs.cloudflare.com" not in html_text

    vendor_dir = Path(__file__).resolve().parent.parent / "app" / "static" / "vendor"
    assert (vendor_dir / "fonts.css").exists()
    assert list((vendor_dir / "fonts").glob("*.woff2"))
    assert (vendor_dir / "licenses" / "Inter-OFL.txt").exists()
    assert (vendor_dir / "licenses" / "Sora-OFL.txt").exists()
    assert (vendor_dir / "licenses" / "JetBrainsMono-OFL.txt").exists()
    assert (vendor_dir / "licenses" / "DOMPurify-LICENSE.txt").exists()

    page = browser_context.new_page()

    # Track any unexpected dialogs, console errors, page errors, CSP violations, or external hosts
    alert_triggered = []
    console_errors = []
    page_errors = []
    external_urls = []
    page.on("dialog", lambda dialog: (alert_triggered.append(dialog.message), dialog.dismiss()))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on(
        "request",
        lambda req: external_urls.append(req.url)
        if not (req.url.startswith(live_server_url) or req.url.startswith("data:"))
        else None,
    )

    for width, height in ((1440, 900), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        resp = page.goto(f"{live_server_url}/dashboard")
        assert resp is not None
        csp = resp.headers.get("content-security-policy", "")
        assert "default-src 'self'" in csp and "script-src 'self'" in csp
        page.wait_for_selector(".tile-hero", timeout=8000)

    # Check title and API key modal
    assert "Enterprise AI Employee" in page.title()
    assert page.locator("#api-key-prompt-modal").count() > 0

    # Inject XSS payload via DOMPurify + verify fail-closed escapeHtml when DOMPurify is absent
    sanitized_output = page.evaluate("""() => {
        const payload = '<img src=x onerror="alert(1)"><b>Safe Bold</b>';
        return window.DOMPurify ? window.DOMPurify.sanitize(payload) : 'DOMPurify_missing';
    }""")
    fail_closed_html = page.evaluate("""() => {
        const saved = window.DOMPurify;
        window.DOMPurify = undefined;
        try {
            return window.AppUI.sanitizeAndRenderMarkdown('<img src=x onerror=alert(1)>hello');
        } finally {
            window.DOMPurify = saved;
        }
    }""")

    # Verify onerror attribute is completely stripped by DOMPurify & fail-closed escapes raw HTML
    assert 'onerror="alert(1)"' not in sanitized_output
    assert "onerror" not in sanitized_output
    assert "<b>Safe Bold</b>" in sanitized_output
    assert "<img" not in fail_closed_html and "&lt;" in fail_closed_html
    assert len(alert_triggered) == 0, "XSS execution detected!"
    assert console_errors == [], f"Unexpected console errors: {console_errors}"
    assert page_errors == [], f"Unexpected page errors: {page_errors}"
    assert external_urls == [], f"Unexpected external requests: {external_urls}"

    page.close()


def test_screen_1_home_loads_and_calls_endpoints(browser_context, live_server_url):
    """
    Screen 1 (Home): Verifies bento grid layout and endpoint calls (/health, /tools, etc.).
    """
    page = browser_context.new_page()
    calls = []
    failed_http = []
    page_errors = []
    page.on("request", lambda req: calls.append(req.url))
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("response", lambda resp: failed_http.append((resp.status, resp.url)) if resp.status >= 400 and resp.url.startswith(live_server_url) else None)

    page.goto(f"{live_server_url}/dashboard")
    page.wait_for_selector(".tile-hero", timeout=8000)

    # Verify Home screen is active by default
    assert "active" in (page.locator("#screen-home").get_attribute("class") or "")
    assert page.locator(".hero-title").inner_text() == "What should we get done today?"

    deadline = time.time() + 5.0
    while time.time() < deadline:
        call_str = " ".join(calls)
        if all(p in call_str for p in ("/health", "/usage", "/tools", "/knowledge-base/stats", "/workflows/tasks", "/sessions")):
            break
        page.wait_for_timeout(150)

    call_str = " ".join(calls)
    assert "/health" in call_str
    assert "/usage" in call_str
    assert "/tools" in call_str
    assert "/knowledge-base/stats" in call_str
    assert "/workflows/tasks" in call_str
    assert "/sessions" in call_str
    page.wait_for_function(
        "() => { const el = document.getElementById('home-usage-requests'); return el && el.textContent && el.textContent.includes('/'); }",
        timeout=5000,
    )
    usage_text = page.locator("#home-usage-requests").inner_text()
    assert "/" in usage_text
    assert page.locator("#app-footer-version").inner_text().startswith("v0.")
    assert failed_http == []
    assert page_errors == []

    page.close()


def test_markdown_rendering_and_home_workflow_counts(browser_context, live_server_url):
    """Home displays real workflow counts/pending alerts and Markdown tables/headings render cleanly."""
    page = browser_context.new_page()

    # Pre-create 1 workflow in awaiting_approval state
    plan_res = page.request.post(
        f"{live_server_url}/workflows/plan",
        data=json.dumps({"goal": "Review quarterly financial ledger"}),
        headers={"Content-Type": "application/json"},
    )
    task_id = plan_res.json()["task_id"]
    page.request.post(
        f"{live_server_url}/workflows/tasks/{task_id}/approval-request",
        data=json.dumps({"action_description": "Publish Q4 ledger summary"}),
        headers={"Content-Type": "application/json"},
    )

    page.goto(f"{live_server_url}/dashboard")
    page.wait_for_selector("#home-usage-workflows", timeout=8000)
    page.wait_for_function(
        "() => document.getElementById('home-approval-badge') && Number(document.getElementById('home-approval-badge').textContent) >= 1",
        timeout=8000,
    )

    tasks_list = page.request.get(f"{live_server_url}/workflows/tasks").json()["tasks"]
    assert int(page.locator("#home-usage-workflows").inner_text()) == len(tasks_list)
    assert page.locator("#home-preview-task-id").inner_text() == f"#{task_id}"

    # Verify local marked + table CSS + empty session Resume & Delete Session button
    page.locator("#tab-assistant").click()
    assert page.evaluate("() => Boolean(window.marked && typeof window.marked.parse === 'function')")
    rendered_html = page.evaluate("""() => {
        const md = "## Summary\\n\\nPolicy term [1] applies [2].\\n\\n| Metric | Value |\\n|---|---|\\n| Revenue | 100 |\\n\\n```python\\narr = [0, 1]\\nprint(arr[0])\\n```";
        const html = window.AppUI.sanitizeAndRenderMarkdown(md);
        document.getElementById('assistant-result-body').innerHTML = html;
        return html;
    }""")
    assert "<h" in rendered_html
    assert "<table>" in rendered_html
    assert "<pre><code" in rendered_html
    assert page.locator("#assistant-result-body .citation-marker").count() == 2
    assert page.locator("#assistant-result-body pre code .citation-marker").count() == 0
    assert page.evaluate(
        "() => getComputedStyle(document.querySelector('#assistant-result-body table')).borderCollapse"
    ) == "collapse"

    # Delete Session button confirms with user before calling DELETE /chat/{session_id}
    page.locator("#assistant-followup-input").fill("Session delete test prompt")
    with page.expect_response(lambda res: "/chat" in res.url and res.request.method == "POST" and res.status == 200, timeout=10000):
        page.locator("#btn-assistant-send").click()
    page.wait_for_selector(".plan-step-item", timeout=8000)
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(lambda res: "/chat/" in res.url and res.request.method == "DELETE" and res.status == 200, timeout=8000):
        page.locator("#btn-assistant-delete-session").click()
    page.close()


def test_screen_2_assistant_loads_and_calls_chat(browser_context, live_server_url):
    """
    Screen 2 (Assistant): Switches to assistant, submits task prompt, and verifies POST /chat.
    """
    page = browser_context.new_page()
    page.goto(f"{live_server_url}/dashboard")
    page.wait_for_selector(".tile-hero", timeout=8000)

    # Switch to Assistant tab
    page.locator("#tab-assistant").click()
    page.wait_for_selector("#assistant-plan-card", timeout=5000)
    assert "active" in (page.locator("#screen-assistant").get_attribute("class") or "")

    # Submit task via follow-up form
    page.locator("#assistant-followup-input").fill("What is the company leave policy?")
    with page.expect_response(lambda res: "/chat" in res.url and res.status == 200, timeout=10000):
        page.locator("#btn-assistant-send").click()

    page.wait_for_selector(".plan-step-item", timeout=8000)
    assert page.locator("#assistant-plan-status").inner_text() == "Completed"
    assert len(page.locator("#assistant-result-body").inner_text()) > 0

    page.close()


def test_screen_3_approvals_loads_and_calls_workflows(browser_context, live_server_url):
    """
    Screen 3 (Approvals): Switches to approvals, verifies filter pills, status classification, and actions.
    """
    page = browser_context.new_page()

    # Pre-create a workflow plan (unapproved in_progress) so approvals screen has items
    plan_res = page.request.post(
        f"{live_server_url}/workflows/plan",
        data=json.dumps({"goal": "Deploy automated infrastructure updates"}),
        headers={"Content-Type": "application/json"}
    )
    created_tid = plan_res.json()["task_id"]

    page.goto(f"{live_server_url}/dashboard")
    page.wait_for_selector(".tile-hero", timeout=8000)

    # Switch to Approvals tab
    with page.expect_response(lambda res: "/workflows/tasks" in res.url and res.status == 200, timeout=8000):
        page.locator("#tab-approvals").click()

    page.wait_for_selector(".approval-list-item", timeout=8000)
    assert "active" in (page.locator("#screen-approvals").get_attribute("class") or "")
    assert page.locator(".filter-pill").count() == 4
    assert int(page.locator("#count-pending").inner_text()) >= 1
    assert page.locator("#detail-task-goal").inner_text() != ""
    # Wait until detail steps & audit logs actually render from /workflows/tasks/{id} details payload
    page.wait_for_function(
        "() => document.querySelectorAll('#detail-steps-tbody tr').length >= 1 && !document.getElementById('detail-steps-tbody').innerText.includes('No steps declared')",
        timeout=8000,
    )
    assert page.locator("#detail-steps-tbody tr").count() >= 1
    assert "No audit entries recorded yet" not in page.locator("#detail-audit-list").inner_text()
    assert page.locator("#detail-steps-table thead th").last.inner_text() == "Gate"

    # Approving disables Approve button while keeping status in Approved filter
    page.evaluate(f"() => window.ApprovalsController.selectTask('{created_tid}')")
    with page.expect_response(lambda res: f"/{created_tid}/approve" in res.url and res.status == 200, timeout=8000):
        page.locator("#btn-detail-approve").click()
    page.wait_for_function(
        "() => document.getElementById('btn-detail-approve').disabled === true && document.getElementById('detail-status-tag').innerText === 'APPROVED'",
        timeout=5000,
    )

    # Reject disables action buttons
    with page.expect_response(lambda res: "/approve" in res.url and res.status == 200, timeout=8000):
        page.locator("#btn-detail-reject").click()
    page.wait_for_function(
        "() => document.getElementById('btn-detail-approve').disabled === true && document.getElementById('btn-detail-reject').disabled === true",
        timeout=5000,
    )

    page.close()


def test_screen_4_library_loads_and_calls_knowledge_base(browser_context, live_server_url):
    """
    Screen 4 (Library): Switches to library, verifies stats, access card visibility, & document table.
    """
    page = browser_context.new_page()
    page.goto(f"{live_server_url}/dashboard")
    page.wait_for_selector(".tile-hero", timeout=8000)

    # Switch to Library tab
    with page.expect_response(lambda res: "/knowledge-base/documents" in res.url and res.status == 200, timeout=8000):
        page.locator("#tab-library").click()

    page.wait_for_selector("#lib-empty-state", timeout=8000)
    assert "active" in (page.locator("#screen-library").get_attribute("class") or "")
    assert "Your library is empty" in page.locator("#lib-empty-state").inner_text()
    assert page.locator("#lib-stat-admin-card").is_visible()
    assert page.locator("#btn-lib-empty-upload").is_visible()
    assert page.locator("#btn-lib-rebuild").is_visible()

    page.close()


def test_dashboard_prompts_for_api_key_on_first_load(browser_context, live_server_url, monkeypatch):
    """When auth is active, dashboard shows user-friendly Sign In / Sign Up portal (no APP_API_KEY option) and persists login."""
    from app.config.settings import settings

    valid_key = "test-first-run-key-1234567890123456"
    monkeypatch.setattr(settings, "app_api_key", valid_key)
    monkeypatch.setattr(settings, "allow_public_signup", True)
    page = browser_context.new_page()
    page2 = None
    email = "dashboard-modal-user@company.com"
    password = "UserFriendlyPass!123"
    try:
        page.goto(f"{live_server_url}/dashboard")

        modal = page.locator("#api-key-prompt-modal")
        modal.wait_for(state="visible", timeout=8000)
        assert "hidden" not in (modal.get_attribute("class") or "")
        assert "hidden" in (page.locator("#btn-cancel-api-key").get_attribute("class") or "")
        assert page.locator("#remember-api-key-checkbox").is_checked()

        # APP_API_KEY option must be completely removed from the UI
        assert page.locator("#auth-tab-apikey").count() == 0
        assert page.locator("#prompt-api-key-input").count() == 0
        assert "APP_API_KEY" not in modal.inner_text()

        # Sign In with bad password shows friendly inline error
        page.locator("#signin-email-input").fill(email)
        page.locator("#signin-password-input").fill("wrong-password")
        page.locator("#btn-modal-signin").click()
        err_box = page.locator("#modal-api-key-error")
        err_box.wait_for(state="visible", timeout=5000)
        assert "Invalid email or password" in err_box.inner_text()
        assert "hidden" not in (modal.get_attribute("class") or "")

        # Create Account directly in the dashboard portal modal
        page.locator("#auth-tab-signup").click()
        page.locator("#signup-name-input").fill("Aarav Sharma")
        page.locator("#signup-email-input").fill(email)
        page.locator("#signup-password-input").fill(password)
        page.locator("#signup-confirm-input").fill(password)
        with page.expect_response(lambda res: "/auth/signup" in res.url and res.status == 201, timeout=8000):
            page.locator("#btn-modal-signup").click()
        modal.wait_for(state="hidden", timeout=5000)
        page.wait_for_function(
            "() => document.querySelector('#home-welcome-greeting')?.textContent?.includes('Welcome back, Aarav')",
            timeout=5000,
        )

        # Opening a new tab or reloading stays signed in with personalized dashboard greeting
        page2 = browser_context.new_page()
        with page2.expect_response(lambda res: "/auth/status" in res.url and res.status == 200, timeout=8000):
            page2.goto(f"{live_server_url}/dashboard")
        page2.wait_for_function(
            "() => document.querySelector('#status-text')?.textContent?.includes('Online')",
            timeout=5000,
        )
        assert "hidden" in (page2.locator("#api-key-prompt-modal").get_attribute("class") or "")
        assert "Aarav" in page2.locator("#user-key-snippet").inner_text()

        page2.reload()
        page2.wait_for_function(
            "() => document.querySelector('#status-text')?.textContent?.includes('Online')",
            timeout=5000,
        )
        assert "hidden" in (page2.locator("#api-key-prompt-modal").get_attribute("class") or "")

        # Sign Out clears saved session and prompts again
        page2.locator("#btn-user-avatar").click()
        page2.locator("#btn-clear-api-key").wait_for(state="visible", timeout=5000)
        with page2.expect_response(lambda res: "/auth/logout" in res.url and res.status == 200, timeout=5000):
            page2.locator("#btn-clear-api-key").click()
        page2.locator("#api-key-prompt-modal").wait_for(state="visible", timeout=5000)
        assert page2.evaluate("() => localStorage.getItem('enterprise_ai_api_key')") is None
        assert page2.evaluate("() => sessionStorage.getItem('enterprise_ai_api_key')") is None
    finally:
        if page2 is not None and not page2.is_closed():
            page2.evaluate(
                "() => { localStorage.removeItem('enterprise_ai_api_key'); sessionStorage.removeItem('enterprise_ai_api_key'); localStorage.removeItem('enterprise_ai_user_profile'); sessionStorage.removeItem('enterprise_ai_user_profile'); }"
            )
            page2.close()
        if not page.is_closed():
            page.evaluate(
                "() => { localStorage.removeItem('enterprise_ai_api_key'); sessionStorage.removeItem('enterprise_ai_api_key'); localStorage.removeItem('enterprise_ai_user_profile'); sessionStorage.removeItem('enterprise_ai_user_profile'); }"
            )
            page.close()


def test_stale_401_response_does_not_wipe_newly_saved_key(browser_context, live_server_url, monkeypatch):
    """A delayed 401 from an old unauthenticated request must not clear a newly saved valid key."""
    from app.config.settings import settings

    valid_key = "test-stale-race-key-123456789012345"
    monkeypatch.setattr(settings, "app_api_key", valid_key)
    page = browser_context.new_page()
    try:
        # Hold an initial /tools 401 response briefly while the user finishes authenticating
        release_stale = {"ready": False}

        def handle_tools(route):
            auth_header = route.request.headers.get("authorization", "")
            if f"Bearer {valid_key}" not in auth_header and not release_stale["ready"]:
                route.fulfill(status=401, content_type="application/json", body='{"detail":"Unauthorized"}')
                return
            route.continue_()

        page.route("**/tools", handle_tools)
        page.goto(f"{live_server_url}/dashboard")
        page.locator("#api-key-prompt-modal").wait_for(state="visible", timeout=8000)

        # Save the valid key, then trigger an explicit stale unauthenticated call before key mismatch completes
        result = page.evaluate(
            """async (validKey) => {
                // Fire a slow stale call with no key
                const stalePromise = window.AppUI.apiFetch('/tools');
                // Immediately save validKey before the stale call settles
                window.AppUI.setApiKey(validKey, true);
                const staleRes = await stalePromise;
                return {
                    staleStatus: staleRes.status,
                    currentKey: window.AppUI.state.apiKey,
                };
            }""",
            valid_key,
        )
        assert result["staleStatus"] == 401
        assert result["currentKey"] == valid_key
    finally:
        page.evaluate(
            "() => { localStorage.removeItem('enterprise_ai_api_key'); sessionStorage.removeItem('enterprise_ai_api_key'); localStorage.removeItem('enterprise_ai_user_profile'); sessionStorage.removeItem('enterprise_ai_user_profile'); }"
        )
        page.close()


def test_portal_signup_signin_signout_and_persistence(browser_context, live_server_url, monkeypatch):
    """End-to-end user journey through /portal: Sign Up -> /dashboard persistence -> Sign Out -> /login Sign In."""
    from app.config.settings import settings

    monkeypatch.setattr(settings, "app_api_key", "e2e-portal-master-key-12345678")
    monkeypatch.setattr(settings, "allow_public_signup", True)

    page = browser_context.new_page()
    page_errors = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    email = "portal-e2e@company.com"
    password = "PortalPassword!123"
    try:
        # 1. Open dedicated Sign Up portal (/portal?mode=signup) and ensure APP_API_KEY option is removed
        page.goto(f"{live_server_url}/portal?mode=signup")
        page.wait_for_selector("#portal-signup-name", timeout=8000)
        assert page.locator("#portal-tab-apikey").count() == 0
        assert "APP_API_KEY" not in page.locator("body").inner_text()

        page.locator("#portal-signup-name").fill("Keshav Portal")
        page.locator("#portal-signup-email").fill(email)
        page.locator("#portal-signup-password").fill(password)
        page.locator("#portal-signup-confirm").fill(password)
        page.locator("#btn-portal-signup").click()

        # Redirects automatically to /dashboard with no Sign In modal nag
        page.wait_for_url(f"{live_server_url}/dashboard", timeout=8000)
        page.wait_for_function(
            "() => document.querySelector('#status-text')?.textContent?.includes('Online')",
            timeout=8000,
        )
        assert "hidden" in (page.locator("#api-key-prompt-modal").get_attribute("class") or "")
        assert "Keshav" in page.locator("#user-key-snippet").inner_text()

        # Reloading stays signed in without re-prompting
        page.reload()
        page.wait_for_function(
            "() => document.querySelector('#user-key-snippet')?.textContent?.includes('Keshav')",
            timeout=8000,
        )
        assert "hidden" in (page.locator("#api-key-prompt-modal").get_attribute("class") or "")

        # Sign Out from the user modal pill
        page.locator("#btn-user-avatar").click()
        page.locator("#btn-clear-api-key").wait_for(state="visible", timeout=5000)
        page.locator("#btn-clear-api-key").click()
        page.locator("#api-key-prompt-modal").wait_for(state="visible", timeout=5000)

        # Sign back in cleanly via /login
        page.goto(f"{live_server_url}/login")
        page.wait_for_selector("#portal-signin-email", timeout=8000)
        page.locator("#portal-signin-email").fill(email)
        page.locator("#portal-signin-password").fill(password)
        page.locator("#btn-portal-signin").click()

        page.wait_for_url(f"{live_server_url}/dashboard", timeout=8000)
        page.wait_for_function(
            "() => document.querySelector('#user-key-snippet')?.textContent?.includes('Keshav')",
            timeout=8000,
        )
        assert page_errors == []
    finally:
        if not page.is_closed():
            page.evaluate(
                "() => { localStorage.removeItem('enterprise_ai_api_key'); sessionStorage.removeItem('enterprise_ai_api_key'); localStorage.removeItem('enterprise_ai_user_profile'); sessionStorage.removeItem('enterprise_ai_user_profile'); }"
            )
            page.close()


def test_dashboard_renders_friendly_429_and_503_chat_failures(browser_context, live_server_url):
    """Dashboard renders friendly 429 quota and 503 outage messages in .result-error-banner."""
    page = browser_context.new_page()
    page_errors = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    # Intercept /chat with a friendly 429 quota error payload
    page.route(
        "**/chat",
        lambda route: route.fulfill(
            status=429,
            content_type="application/json",
            body=json.dumps(
                {
                    "detail": (
                        "⚠️ **Gemini API Quota Exceeded for `gemini-3.8-flash`**\n\n"
                        "Your Google Gemini API quota or rate limit has been reached."
                    )
                }
            ),
        ),
    )

    page.goto(f"{live_server_url}/dashboard")
    page.wait_for_selector("#home-prompt-input", timeout=8000)
    page.locator("#home-prompt-input").fill("Test quota failure message")
    page.locator("#btn-home-start").click()

    banner = page.locator("#assistant-result-body .result-error-banner")
    banner.wait_for(state="visible", timeout=8000)
    assert "Gemini API Quota Exceeded" in banner.inner_text()
    assert page.locator("#assistant-plan-status").inner_text() == "Failed"

    # Now switch route interception to 503 total model failure and submit follow-up
    page.unroute("**/chat")
    page.route(
        "**/chat",
        lambda route: route.fulfill(
            status=503,
            content_type="application/json",
            body=json.dumps(
                {
                    "detail": (
                        "⚠️ **Google Gemini Service Unavailable (`gemini-3.8-flash`)**\n\n"
                        "Every configured Gemini model failed or is temporarily unavailable."
                    )
                }
            ),
        ),
    )
    page.locator("#assistant-followup-input").fill("Retry during total outage")
    page.locator("#btn-assistant-send").click()

    banner.wait_for(state="visible", timeout=8000)
    page.wait_for_function(
        "() => { const b = document.querySelector('#assistant-result-body .result-error-banner'); "
        "return b && b.textContent.includes('Every configured Gemini model failed'); }",
        timeout=8000,
    )
    assert page_errors == []
    page.close()
