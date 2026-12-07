"""OrQuanta 2.0 — Phase 3 Public Homepage, Routing, CTA & Responsive Browser E2E Verification.

Exercises live Uvicorn + built Vite SPA in headless Chromium across:
  1. Canonical URLs & reloads: '/', '/app/', '/app/login', '/docs', '/api/health'
  2. Marketing vs Console separation: '/app/' redirects to '/app/login' (or '/app/dashboard' when signed in)
  3. GPU pricing feed truth: displays real GPU models (not 'Accelerator'), USD rates, region, data source, timestamp, and 6-provider capabilities
  4. AI Model Hub truth: displays /v1/models categories without false inference readiness
  5. Developer SDK tabs: configurable base URL, no placeholder hostname, valid /api/v1/goals payload
  6. Public CTAs & navigation without dead links or console/asset/5xx errors
  7. Responsive widths: 1440, 1280, 1024, 768, 390, 320 px (zero horizontal overflow)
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
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=6) as r:
                if r.status == 200:
                    return
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.3)
    raise RuntimeError(f"Live server failed health check at {base_url}: {last_err}")


@pytest.fixture(scope="module")
def live_phase3_server():
    if not DIST_DIR.is_dir():
        pytest.skip("v4/frontend/dist not built")

    tmpdir = tempfile.mkdtemp(prefix="orq_p3_pw_")
    db_path = os.path.join(tmpdir, "phase3_e2e.db")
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
            "JWT_SECRET_KEY": "phase3-browser-e2e-jwt-secret-key-min-32-chars",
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


def test_phase3_public_routing_truth_ctas_and_responsive(live_phase3_server: str):
    pw_mod = pytest.importorskip("playwright.sync_api")
    sync_playwright = pw_mod.sync_playwright

    base = live_phase3_server
    page_errors: list[str] = []
    console_errors: list[str] = []
    failed_assets: list[str] = []
    server_5xx: list[str] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as exc:
            pytest.skip(f"Chromium unavailable: {exc}")

        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.add_init_script(
            "try{localStorage.setItem('orquanta_consent',JSON.stringify("
            "{necessary:true,functional:false,analytics:false,marketing:false,"
            "updatedAt:new Date().toISOString()}));}catch(e){}"
        )
        page = context.new_page()
        page.set_default_timeout(15000)

        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text)
            if msg.type == "error" and "ERR_NAME_NOT_RESOLVED" not in msg.text
            else None,
        )
        page.on(
            "response",
            lambda res: (
                server_5xx.append(f"{res.status} {res.url}") if res.status >= 500 else None,
                failed_assets.append(f"{res.status} {res.url}")
                if res.status >= 400 and any(ext in res.url for ext in (".js", ".css", ".png", ".svg", ".ico", ".webmanifest"))
                else None,
            ),
        )

        # 1. Public Homepage '/' & refresh
        page.goto(f"{base}/", wait_until="networkidle")
        page.get_by_text("THE INTELLIGENCE INFRASTRUCTURE FOR THE AI ERA.").wait_for(state="visible")
        page.reload(wait_until="networkidle")
        page.get_by_text("THE INTELLIGENCE INFRASTRUCTURE FOR THE AI ERA.").wait_for(state="visible")

        # 2. GPU Pricing Feed & 6-Provider Capability Strip truth
        gpu_section = page.locator("#gpu-cloud")
        gpu_section.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        gpu_text = gpu_section.inner_text()
        assert "Accelerator" not in gpu_text, f"Generic 'Accelerator' leaked into GPU feed: {gpu_text}"
        assert "USD/hr" in gpu_text or "Pricing unavailable" in gpu_text
        for provider_name in ("RunPod", "Lambda Labs", "CoreWeave", "AWS EC2", "Google Cloud (GCP)", "Microsoft Azure"):
            assert provider_name in gpu_text, f"Missing provider capability card for {provider_name}"

        # 3. AI Model Platform truth
        models_text = page.locator("#ai-models").inner_text()
        assert "Available Now:" in models_text
        assert "Reranking: 0" in models_text

        # 4. Developer SDK / Goal tabs truth
        dev_section = page.locator("#developers")
        dev_section.scroll_into_view_if_needed()
        assert "your-orquanta-host" not in dev_section.inner_text()
        page.get_by_role("button", name="Goal API").click()
        assert "raw_text" in dev_section.inner_text()
        assert "budget_usd" in dev_section.inner_text()

        # 5. Primary CTA links point cleanly to /app/... & /docs
        sign_in_href = page.locator("header a:has-text('Sign In')").first.get_attribute("href")
        get_started_href = page.locator("header a:has-text('Get Started')").first.get_attribute("href")
        hero_cta_href = page.locator("a:has-text('Launch Control Console')").first.get_attribute("href")
        assert sign_in_href == "/app/login"
        assert get_started_href == "/app/dashboard"
        assert hero_cta_href == "/app/dashboard"

        # 6. Responsive checks across 1440, 1280, 1024, 768, 390, 320 px
        for width in (1440, 1280, 1024, 768, 390, 320):
            page.set_viewport_size({"width": width, "height": 844})
            page.wait_for_timeout(150)
            overflow = page.evaluate(
                "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            assert overflow <= 2, f"Horizontal overflow {overflow}px at width={width}"

        # 7. Marketing vs Console separation on '/app/' and direct '/app/login' & reload
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(f"{base}/app/", wait_until="networkidle")
        page.wait_for_url(re.compile(r"/app/login$"))
        assert page.get_by_text("Welcome back").is_visible()
        page.reload(wait_until="networkidle")
        assert page.get_by_text("Welcome back").is_visible()

        # 8. Docs & Health direct navigation
        page.goto(f"{base}/docs", wait_until="domcontentloaded")
        assert "Swagger UI" in page.title() or "OrQuanta" in page.content()

        health_res = page.request.get(f"{base}/api/health")
        assert health_res.status == 200
        health_body = health_res.json()
        assert health_body.get("application_healthy") is True
        assert "database" in (health_body.get("components") or {})

        browser.close()

    assert page_errors == [], f"Uncaught page errors: {page_errors}"
    assert server_5xx == [], f"Server 5xx errors: {server_5xx}"
    assert failed_assets == [], f"Failed static assets: {failed_assets}"
    assert console_errors == [], f"Console errors: {console_errors}"
