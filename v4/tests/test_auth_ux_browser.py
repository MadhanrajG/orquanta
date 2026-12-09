"""End-to-end Playwright customer auth UX verification across desktop, tablet, and mobile viewports."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

import pytest


ROOT_DIR = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_health(base_url: str, proc: subprocess.Popen, timeout_s: float = 45.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn exited early with code {proc.returncode}")
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError(f"Timed out waiting for {base_url}/api/health")


@pytest.fixture(scope="module")
def auth_browser_server():
    dist_index = ROOT_DIR / "v4" / "frontend" / "dist" / "index.html"
    if not dist_index.exists():
        pytest.skip("v4/frontend/dist not built")

    tmpdir = tempfile.mkdtemp(prefix="orquanta_auth_ux_")
    db_path = os.path.join(tmpdir, "auth_ux.db")
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "v4" / "alembic"))
    cfg.set_main_option("prepend_sys_path", str(ROOT_DIR))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(ROOT_DIR),
            "DATABASE_URL": f"sqlite+aiosqlite:///{db_path}",
            "ORQUANTA_SQLITE_PATH": db_path,
            "SELF_IMPROVEMENT_DB": os.path.join(tmpdir, "self_imp.db"),
            "JWT_SECRET_KEY": "auth-ux-playwright-test-secret-32-chars",
            "ORQUANTA_ENCRYPTION_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
            "ENV": "development",
            "ORQUANTA_LOCAL_IN_MEMORY_REVOCATION": "true",
            "CORS_ORIGINS": f"{base_url},http://localhost:{port}",
            "APP_URL": base_url,
            "ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK": "true",
            "USE_REAL_PROVIDERS": "false",
            "USE_REAL_INFERENCE": "false",
            "ORQUANTA_DEMO_MODE": "false",
        }
    )
    env.pop("REDIS_URL", None)

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "v4.api.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_health(base_url, proc)
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_complete_auth_ux_validation_toggle_persistence_logout_and_responsive(auth_browser_server: str):
    pw_mod = pytest.importorskip("playwright.sync_api")
    with pw_mod.sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as exc:
            pytest.skip(f"Chromium unavailable: {exc}")

        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.add_init_script(
            "try{localStorage.setItem('orq_onboarded','1');"
            "localStorage.setItem('orquanta_consent',JSON.stringify("
            "{necessary:true,functional:false,analytics:false,marketing:false,"
            "updatedAt:new Date().toISOString()}));}catch(e){}"
        )
        page = context.new_page()
        page.set_default_timeout(15000)

        page_errors: list[str] = []
        server_5xx: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("response", lambda res: server_5xx.append(f"{res.status} {res.url}") if res.status >= 500 else None)

        # 1. Visit login page & verify password visibility toggle
        page.goto(f"{auth_browser_server}/app/login", wait_until="networkidle")
        pw_input = page.locator("#auth-password")
        assert pw_input.get_attribute("type") == "password"
        page.get_by_role("button", name="Show password").click()
        assert pw_input.get_attribute("type") == "text"
        page.get_by_role("button", name="Hide password").click()
        assert pw_input.get_attribute("type") == "password"

        # 2. Client-side malformed email validation (no raw JSON / tracebacks)
        page.fill("#auth-email", "not-an-email")
        page.fill("#auth-password", "SomePass123!")
        page.click("#auth-submit")
        page.locator("#auth-error-alert").wait_for(state="visible")
        alert_text = page.locator("#auth-error-alert").inner_text()
        assert "valid email" in alert_text.lower()
        assert "[object Object]" not in alert_text

        # 3. Unknown credentials error handling
        email = f"ux-{uuid.uuid4().hex[:8]}@orquanta.test"
        password = "UxStrongPass#123"
        page.fill("#auth-email", email)
        page.fill("#auth-password", "WrongPassword123!")
        page.click("#auth-submit")
        page.locator("#auth-error-alert").wait_for(state="visible")
        assert "invalid email or password" in page.locator("#auth-error-alert").inner_text().lower()

        # 4. Switch to Register -> password mismatch error -> successful registration -> Dashboard
        page.get_by_role("button", name="Create an account").click()
        page.fill("#reg-name", "UX Engineer")
        page.fill("#auth-email", email)
        page.fill("#auth-password", password)
        page.fill("#auth-confirm-password", "DifferentPass#123")
        page.click("#auth-submit")
        page.locator("#auth-error-alert").wait_for(state="visible")
        assert "do not match" in page.locator("#auth-error-alert").inner_text().lower()

        page.fill("#auth-confirm-password", password)
        page.click("#auth-submit")
        page.get_by_text("Submit Goal").first.wait_for(state="visible", timeout=15000)

        # 5. Session persistence across full page reload
        page.reload(wait_until="networkidle")
        page.get_by_text("Submit Goal").first.wait_for(state="visible", timeout=15000)

        # 6. Logout calls /auth/logout and revokes access; protected routes redirect back to /login
        logout_reqs: list[int] = []
        page.on("response", lambda r: logout_reqs.append(r.status) if "/auth/logout" in r.url else None)
        page.get_by_role("button", name="Sign out").click()
        page.wait_for_timeout(800)
        page.goto(f"{auth_browser_server}/app/dashboard", wait_until="networkidle")
        page.get_by_text("Welcome back").wait_for(state="visible")
        assert 200 in logout_reqs

        # 7. Forgot password anti-enumeration + verify-email resend form
        page.goto(f"{auth_browser_server}/app/forgot-password", wait_until="networkidle")
        page.get_by_placeholder("you@company.com").fill(email)
        page.get_by_role("button", name="Send Reset Link").click()
        page.get_by_text("Check your inbox").wait_for(state="visible")

        page.goto(f"{auth_browser_server}/app/resend-verification", wait_until="networkidle")
        page.locator("#verify-resend-email").fill(email)
        page.get_by_role("button", name="Send link").click()
        page.get_by_text("Check Your Inbox").wait_for(state="visible")

        # 8. Responsive overflow checks at 1440, 768, 390, 320 px on /app/login
        for vw in (1440, 768, 390, 320):
            page.set_viewport_size({"width": vw, "height": 844})
            page.goto(f"{auth_browser_server}/app/login", wait_until="networkidle")
            overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
            assert not overflow, f"Horizontal overflow detected on /app/login at width={vw}"

        assert not page_errors, f"Uncaught page errors: {page_errors}"
        assert not server_5xx, f"Unexpected 5xx responses: {server_5xx}"
        browser.close()
