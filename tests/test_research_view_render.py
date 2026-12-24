"""Does the research view reach the page?

`tests/test_research_session.py` and `tests/test_research_p2.py` drive the session
object directly. Nothing opens the page, so the wiring in `showSession()` — which
sets the title, the status line, the report HTML, and calls `renderRounds()` /
`renderDraft()` / `renderRequests()` — had never been exercised against a real
server response.

A session needs an AI model to produce a *meaningful* draft, so what is asserted
here is the part that must hold without one: the session reaches the page, its
question and status are shown, and the report body is not empty. The degraded
report the pipeline produces without a model is a correct outcome, not a failure.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
playwright = pytest.importorskip("playwright.sync_api", reason="playwright not installed")


@pytest.fixture(scope="module")
def research_server(tmp_path_factory):
    import sys

    sys.path.insert(0, str(REPO_ROOT))

    work = tmp_path_factory.mktemp("research-live")
    (work / "config.json").write_text(
        (REPO_ROOT / "data" / "config.example.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    os.environ["PERISCOPE_DATA_DIR"] = str(work)
    os.environ["PERISCOPE_SCRATCH_DIR"] = str(work)
    os.environ["NO_PROXY"] = "127.0.0.1,localhost,::1"

    from periscope.collection.platforms.browser import ensure_env

    ensure_env()
    pw_tmp = REPO_ROOT / ".pwtmp"
    pw_tmp.mkdir(parents=True, exist_ok=True)
    for name in ("TMPDIR", "TEMP", "TMP"):
        os.environ[name] = str(pw_tmp)

    import uvicorn

    from src.web.app import create_app
    from src.web.server import build_orchestrator

    app = create_app(build_orchestrator(str(work), str(work / "config.json")))
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=8942, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    assert server.started

    yield "http://127.0.0.1:8942"

    server.should_exit = True
    thread.join(timeout=15)


def _launch():
    try:
        pw = playwright.sync_playwright().start()
        return pw, pw.chromium.launch()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"chromium unavailable: {type(exc).__name__}: {exc}")


def test_a_started_session_reaches_the_page(research_server) -> None:
    import httpx

    question = "固态电池量产进展"
    with httpx.Client(base_url=research_server, trust_env=False, timeout=120) as client:
        started = client.post("/api/research/start", json={"question": question})
        assert started.status_code == 200, started.text
        session_id = started.json()["session_id"]

        detail = client.get(f"/api/research/{session_id}")
        assert detail.status_code == 200
        payload = detail.json()
        # The route's contract, which `showSession` consumes field by field.
        for key in ("session", "turns", "draft", "pending_requests", "report", "subquestions"):
            assert key in payload, f"the research detail route stopped returning {key}"
        assert payload["session"]["question"] == question
        assert payload["subquestions"], "a started session should have its first subquestion"

    pw, browser = _launch()
    try:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        page.goto(f"{research_server}/", wait_until="networkidle", timeout=30000)
        time.sleep(1.5)
        page.evaluate("setView('research')")
        page.evaluate(f"showSession({json.dumps(session_id)})")
        time.sleep(2.5)

        assert page.inner_text("#researchTitle").strip() == question, (
            "the session title did not reach the page"
        )
        assert page.inner_text("#sessMeta").strip(), "the status line is empty"
        assert page.locator("#results").get_attribute("hidden") is None, (
            "the results pane stayed hidden after opening a session"
        )
        assert len(page.inner_text("#report")) > 0, "the report body is empty on the page"
        assert question in page.inner_text("body")
        assert errors == [], f"the research view logged errors: {errors}"
    finally:
        browser.close()
        pw.stop()


def test_an_unknown_session_is_reported_not_silently_ignored(research_server) -> None:
    """A failed load must say so, not just leave the pane unchanged.

    `showSession` had `try/finally` and no `catch`, so a 404 rejected the promise
    and nothing happened on screen: the pane kept the previous session with no
    hint that the load failed. Every other network entry point (`ask`,
    `stepRound`, `doImport`) reports through `toast`, so this one has to as well.

    Asserting only "the title did not change" would pass for a silent failure too,
    which is exactly the bug — the assertion is on the toast text.
    """
    pw, browser = _launch()
    try:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.goto(f"{research_server}/", wait_until="networkidle", timeout=30000)
        time.sleep(1.5)
        page.evaluate("setView('research')")

        before = page.inner_text("#researchTitle")
        page.evaluate("showSession('ses_does_not_exist')")
        time.sleep(1.5)

        after = page.inner_text("#researchTitle")
        assert after == before, (
            f"a failed session load changed the title from {before!r} to {after!r}"
        )

        toast_text = page.inner_text("#toast").strip()
        assert toast_text, (
            "the failed load produced no toast; the user sees nothing and cannot "
            "tell a stale bookmark from a working session"
        )
        assert page.locator("#toast").get_attribute("class").find("show") >= 0, (
            f"the toast element was filled but not shown: {toast_text!r}"
        )
    finally:
        browser.close()
        pw.stop()
