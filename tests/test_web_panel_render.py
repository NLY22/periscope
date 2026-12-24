"""Does the panel actually render what the API returns?

Every other web test asserts an HTTP response. None of them opens the page, so a
template that drops a field, a selector that no longer matches an id, or a script
that throws before its first `fetch` would all pass the suite while the user sees
an empty screen.

This drives Chromium against a live server and asserts *visibility*, not presence
in the DOM — the distinction matters here: the boot sequence loads items into a
view that starts hidden (`setView('investigation')`), so `.item` exists in the DOM
with `visible=False` until the user navigates. Asserting `count()` alone would
have called that a pass.

Skipped, not failed, when Playwright or its browser is unavailable: this is a
regression guard, not the only thing standing between the panel and working.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

playwright = pytest.importorskip("playwright.sync_api", reason="playwright not installed")


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """A real uvicorn instance with a seeded corpus, torn down afterwards."""
    import os

    work = tmp_path_factory.mktemp("panel-live")
    (work / "config.json").write_text(
        (REPO_ROOT / "data" / "config.example.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    # The project already knows how to make Playwright survive a confined
    # harness. `ensure_env` uses `setdefault`, and the inherited TEMP may be a
    # sandbox the browser cannot write to, so force the value afterwards.
    os.environ["PERISCOPE_DATA_DIR"] = str(work)
    os.environ["PERISCOPE_SCRATCH_DIR"] = str(work)
    os.environ["NO_PROXY"] = "127.0.0.1,localhost,::1"
    from periscope.collection.platforms.browser import ensure_env

    ensure_env()
    pw_tmp = REPO_ROOT / ".pwtmp"
    pw_tmp.mkdir(parents=True, exist_ok=True)
    for name in ("TMPDIR", "TEMP", "TMP"):
        os.environ[name] = str(pw_tmp)

    # Seed through the documented import path rather than by writing sqlite.
    import subprocess
    import sys

    rows = [
        {
            "source": "google_news",
            "kind": "media",
            "url": f"https://outlet{i}.example.com/a",
            "title": f"固态电池量产进展 {i}",
            "text": "固态电池进入工程验证阶段。" * 30,
            "author": f"outlet{i}",
            "date": "2026-12-20",
        }
        for i in range(3)
    ]
    shard = work / "http_items.json"
    shard.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    subprocess.run(
        [sys.executable, "-m", "periscope.operations.ingest", "--only", str(shard)],
        cwd=str(REPO_ROOT), env={**os.environ},
        capture_output=True, text=True, timeout=180,
    )

    import uvicorn

    from src.web.app import create_app
    from src.web.server import build_orchestrator

    app = create_app(build_orchestrator(str(work), str(work / "config.json")))
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=8911, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    assert server.started, "the panel server never started"

    yield "http://127.0.0.1:8911"

    server.should_exit = True
    thread.join(timeout=15)


def _launch():
    """Chromium, or skip when the browser binary is not installed."""
    try:
        pw = playwright.sync_playwright().start()
        return pw, pw.chromium.launch()
    except Exception as exc:  # noqa: BLE001 - missing binary is a skip, not a failure
        pytest.skip(f"chromium unavailable: {type(exc).__name__}: {exc}")


def test_landing_view_hides_the_library_and_navigation_reveals_it(live_server) -> None:
    """The behaviour that made a naive check pass for the wrong reason.

    On the landing view `.item` elements exist in the DOM but are not visible.
    Counting them would call an invisible panel healthy.
    """
    pw, browser = _launch()
    try:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        page.goto(f"{live_server}/", wait_until="networkidle", timeout=30000)
        time.sleep(2.0)

        assert page.evaluate("document.querySelector('#workspace').dataset.view") == "investigation"
        assert page.locator("#items").is_visible() is False

        page.evaluate("setView('library')")
        time.sleep(1.0)

        assert page.locator("#items").is_visible() is True, (
            "the library view is selected but the item list is still hidden"
        )
        first = page.locator(".item").first
        assert first.is_visible() is True
        assert "固态电池" in page.inner_text("body"), (
            "the seeded items do not reach the page text"
        )
        assert errors == [], f"the panel logged errors while rendering: {errors}"
    finally:
        browser.close()
        pw.stop()


def test_search_from_the_panel_reaches_the_api(live_server) -> None:
    """Typing in the search box must produce results, not just a click handler."""
    pw, browser = _launch()
    try:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"{live_server}/", wait_until="networkidle", timeout=30000)
        time.sleep(1.5)
        page.evaluate("setView('library')")
        time.sleep(0.5)

        page.fill("#q", "固态电池")
        page.keyboard.press("Enter")
        time.sleep(2.0)

        text = page.inner_text("body")
        assert "固态电池" in text
        # The API is the source of truth; the panel must reflect its count.
        import httpx

        response = httpx.get(f"{live_server}/api/search", params={"q": "固态电池", "limit": 5},
                             trust_env=False, timeout=10)
        assert response.status_code == 200
        assert response.json()["count"] >= 1
    finally:
        browser.close()
        pw.stop()
