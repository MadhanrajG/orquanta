"""OrQuanta 2.0 — Phase 13 Real Browser E2E Journeys (Playwright + Live Uvicorn + Vite SPA).

Launches an isolated FastAPI (`uvicorn v4.api.main:app`) server serving the built
React SPA (`v4/frontend/dist`) against an ephemeral SQLite DB at Alembic `head`
(010_durable_billing_and_notebooks), and exercises real browser clicks and HTTP calls
across Journeys A-F without browser route-mocking:

  A. Auth & Organization Identity (Register -> Login -> API Key create & revoke)
  B. GPU Cloud & Job Execution (GPU Cloud -> JobManager -> submit local CPU job -> audit log)
  C. Model Hub & Playground Inference (Model Hub -> Playground chat prompt/response)
  D. Agentic Execution (Goals submit -> Agent Monitor)
  E. Knowledge & RAG (Upload document -> Search -> Source verify -> Delete document)
  F. Usage, Cost, Billing & Free Tier (Cost Analytics -> fail-closed Billing -> Free Tier notebook)

Skips cleanly if `playwright` is not installed (e.g. minimal Python CI images) or if
`v4/frontend/dist` has not been built.
"""
from __future__ import annotations

import os
import re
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
DIST_DIR = ROOT_DIR / "v4" / "frontend" / "dist"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_health(base_url: str, proc: subprocess.Popen, timeout_s: float = 45.0) -> None:
    deadline = time.time() + timeout_s
    last_err = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Uvicorn exited early with code {proc.returncode}")
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=6) as r:
                if r.status == 200:
                    return
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.3)
    raise RuntimeError(f"Live server failed health check at {base_url}: {last_err}")


def _dismiss_consent(page) -> None:
    """Dismiss the GDPR consent dialog if present so it does not block clicks.

    A real user must interact with this banner; the E2E journeys do the same.
    """
    try:
        dialog = page.locator('[role="dialog"][aria-label="Your privacy choices"]')
        if dialog.count() > 0 and dialog.first.is_visible():
            btn = dialog.get_by_role(
                "button", name=re.compile(r"accept|allow all|agree|save|reject all|essential only", re.I)
            )
            if btn.count() > 0:
                btn.first.click()
                page.wait_for_timeout(300)
    except Exception:
        pass


@pytest.fixture(scope="module")
def live_browser_server():
    if not DIST_DIR.is_dir():
        pytest.skip("v4/frontend/dist not built; run npm run build in v4/frontend first")

    tmpdir = tempfile.mkdtemp(prefix="orq_pw_e2e_")
    db_path = os.path.join(tmpdir, "browser_e2e.db")
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("REDIS_URL", None)
    env.update(
        {
            "PYTHONPATH": str(ROOT_DIR),
            "ENV": "development",
            "ORQUANTA_ENV": "development",
            "ORQUANTA_SQLITE_PATH": db_path,
            "SELF_IMPROVEMENT_DB": os.path.join(tmpdir, "self_imp.db"),
            "JWT_SECRET_KEY": "playwright-browser-e2e-jwt-secret-key-min-32-chars",
            "ORQUANTA_ENCRYPTION_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            "LLM_PROVIDER": "mock",
            "USE_REAL_PROVIDERS": "false",
            "USE_REAL_INFERENCE": "false",
            "ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK": "true",
            "ORQUANTA_LOCAL_IN_MEMORY_REVOCATION": "true",
            "CORS_ORIGINS": f"{base_url},http://localhost:{port}",
            "API_RATE_LIMIT_REQUESTS": "1000",
        }
    )

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "v4.api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_health(base_url, proc, timeout_s=45.0)
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_real_browser_journeys_a_through_f(live_browser_server: str):
    pw_mod = pytest.importorskip("playwright.sync_api")
    sync_playwright = pw_mod.sync_playwright

    base = live_browser_server
    email = f"pw-e2e-{uuid.uuid4().hex[:8]}@orquanta.test"
    password = "BrowserE2E!Pass99"

    page_errors: list[str] = []
    server_5xx: list[str] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as exc:
            pytest.skip(f"Chromium unavailable in this environment: {exc}")

        context = browser.new_context(viewport={"width": 1366, "height": 860}, accept_downloads=True)
        # Seed returning-user state so the onboarding and consent overlays do not
        # block the journeys (a real returning user has already dismissed them).
        context.add_init_script(
            "try{localStorage.setItem('orq_onboarded','1');"
            "localStorage.setItem('orquanta_consent',JSON.stringify("
            "{necessary:true,functional:false,analytics:false,marketing:false,"
            "updatedAt:new Date().toISOString()}));}catch(e){}"
        )
        page = context.new_page()
        page.set_default_timeout(15000)
        console_errs: list[str] = []
        http_4xx_5xx: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("console", lambda msg: console_errs.append(f"[{msg.type}] {msg.text}") if msg.type in ("error", "warning") else None)
        page.on(
            "response",
            lambda res: (
                http_4xx_5xx.append(f"{res.status} {res.url}"),
                server_5xx.append(f"{res.status} {res.url}") if res.status >= 500 and "/v1/billing/" not in res.url else None,
            ),
        )

        # ── Journey A: Register -> Login -> API Key create & revoke ───────────
        page.goto(f"{base}/app/login", wait_until="networkidle")
        _dismiss_consent(page)
        page.get_by_role("button", name="Create an account").click()
        page.fill("#reg-name", "Playwright CTO")
        page.fill("#auth-email", email)
        page.fill("#auth-password", password)
        if page.locator("#auth-confirm-password").count() > 0:
            page.fill("#auth-confirm-password", password)
        page.click("#auth-submit")
        try:
            page.get_by_text("Submit Goal").first.wait_for(state="visible", timeout=15000)
        except Exception as exc:
            alert = page.locator("[role='alert']").all_inner_texts()
            raise AssertionError(f"Login/Register failed: alert={alert} http={http_4xx_5xx} console={console_errs} pageerrors={page_errors} url={page.url}") from exc

        # Verify onboarding modal if shown can be dismissed safely cleanly
        for btn_name in ("Skip for now", "Skip setup", "Skip", "Get Started", "Close", "Accept"):
            btn = page.get_by_role("button", name=btn_name)
            if btn.count() > 0 and btn.first.is_visible():
                btn.first.click()
                page.wait_for_timeout(200)
                break
        else:
            page.keyboard.press("Escape")

        page.goto(f"{base}/app/api-keys", wait_until="networkidle")
        page.fill("#key-name", "pw-ci-key")
        page.get_by_role("button", name="Create key").click()
        page.get_by_text("Key created — copy it now").wait_for(state="visible")
        page.get_by_text("pw-ci-key").first.wait_for(state="visible")
        page.get_by_role("button", name="Revoke").first.click()
        page.get_by_text("No API keys yet").wait_for(state="visible")

        # ── Journey B: GPU Cloud discovery & Local CPU Job creation ───────────
        page.goto(f"{base}/app/gpu", wait_until="networkidle")
        page.get_by_text("GPU Cloud").first.wait_for(state="visible")

        page.goto(f"{base}/app/jobs", wait_until="networkidle")
        page.get_by_role("button", name="New Job").click()
        page.locator("#job-form textarea").first.fill("Playwright browser CPU verification job")
        page.get_by_role("button", name="Schedule Job").click()
        page.get_by_text("Playwright browser CPU verification job").first.wait_for(state="visible")

        page.goto(f"{base}/app/audit", wait_until="networkidle")
        page.get_by_text("Audit").first.wait_for(state="visible")

        # ── Journey C: Model Hub & Playground Inference ───────────────────────
        page.goto(f"{base}/app/models", wait_until="networkidle")
        page.get_by_role("button", name="Check Fit").first.wait_for(state="visible")

        page.goto(f"{base}/app/playground", wait_until="networkidle")
        page.get_by_text("Playground").first.wait_for(state="visible")
        prompt_box = page.locator("textarea").last
        prompt_box.fill("Hello from live Chromium test")
        prompt_box.press("Control+Enter")
        # Fallback click send button if Control+Enter isn't bound
        send_btns = page.locator("button[type='submit']")
        if send_btns.count() > 0 and send_btns.last.is_enabled():
            try:
                send_btns.last.click(timeout=2000)
            except Exception:
                pass
        page.locator("pre", has_text="Hello from live Chromium test").first.wait_for(state="visible")

        # ── Journey D: Agentic Goal Submission & Agent Monitor ────────────────
        page.goto(f"{base}/app/goals", wait_until="networkidle")
        page.fill("#goal-input", "Run quick diagnostics on local CPU worker")
        page.click("#submit-goal-btn")
        page.goto(f"{base}/app/agents", wait_until="networkidle")
        page.get_by_text("Agent Monitor").first.wait_for(state="visible")

        # ── Journey E: Knowledge Base / RAG Upload -> Search -> Delete ────────
        page.goto(f"{base}/app/knowledge", wait_until="networkidle")
        doc_path = os.path.join(tempfile.gettempdir(), f"pw_rag_{uuid.uuid4().hex[:6]}.txt")
        with open(doc_path, "w", encoding="utf-8") as fh:
            fh.write("OrQuanta supports durable PostgreSQL job leases and Alembic migration 010 billing tables.")
        try:
            page.locator("input[type='file']").set_input_files(doc_path)
            page.get_by_text(os.path.basename(doc_path)).first.wait_for(state="visible")
            page.get_by_placeholder("Search passages or ask a question").fill("Alembic migration 010")
            page.get_by_role("button", name="Search").click()
            page.get_by_text("matching chunk(s)").first.wait_for(state="visible")
            page.get_by_role("button", name="Delete").first.click()
            page.get_by_text("No documents yet").wait_for(state="visible")
        finally:
            if os.path.exists(doc_path):
                os.remove(doc_path)

        # ── Journey F: Cost Analytics, Fail-Closed Billing & Free Tier ────────
        page.goto(f"{base}/app/costs", wait_until="networkidle")
        page.get_by_text("Cost & Spend Analytics").first.wait_for(state="visible")

        page.goto(f"{base}/app/billing", wait_until="networkidle")
        page.get_by_text("Billing gateway not configured.").first.wait_for(state="visible")

        page.goto(f"{base}/app/free", wait_until="networkidle")
        page.get_by_text("Free GPU Tier").first.wait_for(state="visible")
        page.get_by_role("button", name="Fine-tune LLaMA 3 8B").click()
        page.get_by_role("button", name="Generate Free GPU Notebook").click()
        page.get_by_text("Download .ipynb").first.wait_for(state="visible")
        with page.expect_download() as dl_info:
            page.get_by_role("button", name="Download .ipynb").click()
        dl = dl_info.value
        assert dl.suggested_filename.endswith(".ipynb")

        # ── Core enterprise navigation route crash check ──────────────────────
        for route in ("/app/trust", "/app/observe", "/app/webhooks", "/app/schedules", "/app/deploy", "/app/pricing"):
            page.goto(f"{base}{route}", wait_until="networkidle")
            assert page.locator("body").inner_text().strip() != ""

        browser.close()

    assert page_errors == [], f"Uncaught browser JS errors: {page_errors}"
    assert server_5xx == [], f"Server 5xx errors during live journeys: {server_5xx}"
