"""CLI, Web and MCP must answer the same question the same way.

`tests/test_mcp_parity.py` compares *signatures*: every declared argument is
forwarded, the preview validates through the shared module. Nothing compared the
answers, so a divergence in ranking, limit handling or count semantics would
leave all of them green while the three surfaces told users different things.

Measured with one seeded corpus: the same query returns the same ids in the same
order at limit 1, at a limit larger than the corpus, and when nothing matches.
These tests keep it that way.

CLI is exercised through its module entry point rather than the console script,
so a checkout without `uv sync` still runs this.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

TITLES = [f"同题报道 {i}" for i in range(6)]


@pytest.fixture(scope="module")
def corpus_dir(tmp_path_factory):
    """Six documents with the same title and body, so ordering is well defined."""
    work = tmp_path_factory.mktemp("parity")
    (work / "config.json").write_text(
        (REPO_ROOT / "data" / "config.example.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    rows = [
        {
            "source": "google_news",
            "kind": "media",
            "url": f"https://n{i}.example.com/a",
            "title": TITLES[i],
            "text": "固态电池进入工程验证阶段。" * 30,
            "author": f"n{i}",
            "date": "2026-12-20",
        }
        for i in range(len(TITLES))
    ]
    shard = work / "http_items.json"
    shard.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    env = {
        **os.environ,
        "PERISCOPE_DATA_DIR": str(work),
        "PERISCOPE_SCRATCH_DIR": str(work),
        "NO_PROXY": "127.0.0.1,localhost,::1",
    }
    result = subprocess.run(
        [sys.executable, "-m", "periscope.operations.ingest", "--only", str(shard)],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    db = sqlite3.connect(str(work / "corpus.db"))
    stored = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    db.close()
    assert stored == len(TITLES), f"seeded {stored} items, expected {len(TITLES)}"
    return work, env


@pytest.fixture(scope="module")
def web_base(corpus_dir):
    work, _env = corpus_dir
    import uvicorn

    from src.web.app import create_app
    from src.web.server import build_orchestrator

    app = create_app(build_orchestrator(str(work), str(work / "config.json")))
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=8952, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(120):
        if server.started:
            break
        time.sleep(0.1)
    assert server.started
    yield "http://127.0.0.1:8952"
    server.should_exit = True
    thread.join(timeout=15)


def _mcp_ids(corpus_dir, query: str, limit: int) -> tuple[int, list[str]]:
    work, env = corpus_dir
    previous = {k: os.environ.get(k) for k in ("PERISCOPE_DATA_DIR", "PERISCOPE_SCRATCH_DIR")}
    os.environ.update({"PERISCOPE_DATA_DIR": str(work), "PERISCOPE_SCRATCH_DIR": str(work)})
    try:
        from src.mcp.service import PipelineService

        # A fresh service per call: the module-level one caches a corpus handle
        # opened against whatever data directory was set at import time.
        # `corpus_search` is synchronous — wrapping it in `asyncio.run` hands the
        # runner a dict and raises "a coroutine was expected".
        payload = PipelineService().corpus_search(
            query=query, limit=limit,
            periscope_path=str(REPO_ROOT), config_path=str(work / "config.json"),
        )
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    data = payload or {}
    return data.get("count"), [item.get("id") for item in (data.get("items") or [])]


def _web_ids(web_base: str, query: str, limit: int) -> tuple[int, list[str]]:
    import httpx

    with httpx.Client(base_url=web_base, trust_env=False, timeout=60) as client:
        body = client.get("/api/search", params={"q": query, "limit": limit}).json()
    return body.get("count"), [item.get("id") for item in (body.get("items") or [])]


def _cli(corpus_dir, query: str, limit: int) -> tuple[int, int]:
    """(exit code, number of ranked entries printed)."""
    _work, env = corpus_dir
    env = {**env, "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "-m", "periscope.cli.topic", "--topic", query,
         "--cached-only", "--limit", str(limit)],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )
    entries = sum(1 for line in result.stdout.splitlines() if line.strip().startswith("["))
    return result.returncode, entries


@pytest.mark.parametrize("limit", [1, 3, 20])
def test_mcp_and_web_return_the_same_ids_in_the_same_order(corpus_dir, web_base, limit) -> None:
    mcp_count, mcp_ids = _mcp_ids(corpus_dir, "同题报道", limit)
    web_count, web_ids = _web_ids(web_base, "同题报道", limit)

    assert mcp_count == web_count, f"count differs at limit {limit}: {mcp_count} vs {web_count}"
    assert mcp_ids == web_ids, (
        f"the two surfaces disagree on order at limit {limit}:\n"
        f"  MCP: {mcp_ids}\n  Web: {web_ids}"
    )
    assert len(mcp_ids) == min(limit, len(TITLES))


def test_the_cli_prints_the_same_number_of_entries(corpus_dir, web_base) -> None:
    _mcp_count, web_ids = _web_ids(web_base, "同题报道", 3)
    code, entries = _cli(corpus_dir, "同题报道", 3)

    assert code == 0
    assert entries == len(web_ids), (
        f"CLI printed {entries} ranked entries, Web returned {len(web_ids)}"
    )


def test_no_match_agrees_everywhere(corpus_dir, web_base) -> None:
    mcp_count, mcp_ids = _mcp_ids(corpus_dir, "完全不存在的关键词", 3)
    web_count, web_ids = _web_ids(web_base, "完全不存在的关键词", 3)
    code, entries = _cli(corpus_dir, "完全不存在的关键词", 3)

    assert (mcp_count, mcp_ids) == (0, [])
    assert (web_count, web_ids) == (0, [])
    assert code == 0 and entries == 0


def test_a_limit_above_the_corpus_returns_everything(corpus_dir, web_base) -> None:
    """Neither surface may pad, truncate or error on an oversized limit."""
    mcp_count, mcp_ids = _mcp_ids(corpus_dir, "同题报道", 20)
    web_count, web_ids = _web_ids(web_base, "同题报道", 20)
    assert mcp_count == web_count == len(TITLES)
    assert mcp_ids == web_ids
