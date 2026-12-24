"""What the ingest summary is allowed to claim, and what clustering actually does.

Two related confusions are pinned here, both found by running the real ingest path
on a hand-built shard instead of reading the code:

1. The line printed as `duplicate rate` is `(offered - new) / offered`, i.e. the
   share of rows that were *already stored verbatim*. Five copies of one article
   -- same title, same body, five publishers, five URLs -- report 0.0% because
   every copy has a distinct id. Syndication is a clustering question, so the
   label now says `already stored` and points at `clusters`.
2. The incremental path (`--only`) genuinely leaves `cluster_id` NULL, so
   unclustered copies each count as their own independent source until a full run
   groups them. That is stated in the code and would silently flatter any
   "how many sources agree" tally if it were not.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

BODY = "固态电池量产进入工程验证阶段，多家机构给出 2027 年小批量时间表。" * 8


def _syndicated_shard(directory: Path, copies: int = 5) -> Path:
    """One story republished by `copies` outlets: same text, distinct urls."""
    directory.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "source": "google_news",
            "kind": "media",
            "url": f"https://outlet{i}.example.com/story",
            "title": "固态电池量产进入工程验证阶段",
            "text": BODY,
            "author": f"outlet{i}",
        }
        for i in range(copies)
    ]
    shard = directory / "http_items.json"
    shard.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return shard


@pytest.fixture()
def ingest_env(scratch_path):
    (scratch_path / "config.json").write_text(
        (REPO_ROOT / "data" / "config.example.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PERISCOPE_DATA_DIR": str(scratch_path),
        "PERISCOPE_SCRATCH_DIR": str(scratch_path),
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "PYTHONIOENCODING": "utf-8",
    }
    return scratch_path, env


def test_ingest_reports_stored_repeats_not_syndication(ingest_env) -> None:
    """The summary line must not call syndicated copies a duplicate rate.

    Bite proof is the number itself: five distinct copies of one article are five
    new items, so the "exact repeats" figure is 0% while the truth -- one story --
    only shows up after clustering.
    """
    directory, env = ingest_env
    shard = _syndicated_shard(directory)

    result = subprocess.run(
        [sys.executable, "-m", "periscope.operations.ingest", "--only", str(shard)],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    out = result.stdout

    assert "newly stored : 5" in out, out
    assert "already stored: 0.0%" in out, (
        "the label changed or the number is being computed differently:\n" + out[-800:]
    )
    assert "duplicate rate" not in out, (
        "the misleading label is back; it reports 0% for five copies of one story"
    )


def test_syndicated_copies_collapse_to_one_cluster(ingest_env) -> None:
    """The mechanism the summary points at has to actually work."""
    from src.corpus.store import Corpus

    directory, env = ingest_env
    shard = _syndicated_shard(directory)
    subprocess.run(
        [sys.executable, "-m", "periscope.operations.ingest", "--only", str(shard)],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )

    corpus = Corpus(directory / "corpus.db")
    try:
        stored = corpus._conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        assert stored == 5

        # The incremental path left them ungrouped: this is the hazard.
        null_clusters = corpus._conn.execute(
            "SELECT COUNT(*) FROM items WHERE cluster_id IS NULL"
        ).fetchone()[0]
        assert null_clusters == 5, (
            "incremental ingest started clustering; the comment in ingest.py "
            "that explains the NULL cluster_id is now wrong"
        )

        corpus.recompute_clusters(lookback_rows=None)
        assert corpus.stats()["clusters"] == 1, (
            "five copies of one article did not collapse into a single cluster, "
            "so independent-source counts would read 5x too high"
        )
    finally:
        corpus.close()
