"""A corrupt evidence snapshot must blank one item, not the whole list.

`get_version()` called `json.loads(row[0])` unguarded. The panel asks for every
reference of a round in one screen, so one row whose `snapshot_json` will not
parse turned the whole evidence column into three 500s — measured in a real
browser: the round rendered "3 条资料" with no titles at all, and the console
showed `500 (Internal Server Error)`.

The route already answers 404 for `None`, which is the honest reading of "this
version cannot be shown". The fix is to make a bad row produce `None` instead of
raising past that branch.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from src.corpus.store import Corpus

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


@pytest.fixture()
def versions(scratch_path):
    from periscope.evidence.versions import EvidenceVersions

    corpus = Corpus(scratch_path / "ev.db")
    try:
        yield EvidenceVersions(corpus), corpus
    finally:
        corpus.close()


def _insert(versions, object_id: str, version_id: str, snapshot: str) -> None:
    with versions.conn:
        versions.conn.execute(
            "INSERT OR IGNORE INTO evidence_objects VALUES (?,?,?,?)",
            (object_id, "rss", "article", f"https://example.com/{object_id}"),
        )
        versions.conn.execute(
            "INSERT OR REPLACE INTO evidence_versions VALUES (?,?,?)",
            (version_id, object_id, snapshot),
        )


def test_a_good_snapshot_reads_back(versions) -> None:
    store, _ = versions
    payload = {"title": "固态电池", "url": "https://example.com/a"}
    _insert(store, "obj_ok", "ver_ok", json.dumps(payload, ensure_ascii=False))

    assert store.get_version("obj_ok", "ver_ok") == payload


@pytest.mark.parametrize(
    "snapshot",
    [
        "2026-12-23T10:00:00+00:00",   # the shape a hand-written fixture had
        "{not json",
        "",
        "null trailing",
    ],
)
def test_a_corrupt_snapshot_reads_as_unavailable(versions, snapshot: str) -> None:
    """Returns None so the route answers 404 instead of crashing with 500."""
    store, _ = versions
    _insert(store, "obj_bad", "ver_bad", snapshot)

    assert store.get_version("obj_bad", "ver_bad") is None


def test_a_missing_version_is_still_none(versions) -> None:
    store, _ = versions
    assert store.get_version("obj_none", "ver_none") is None


def test_one_bad_row_does_not_hide_its_neighbours(versions) -> None:
    """The browser case: several references, one of them corrupt."""
    store, _ = versions
    good = {"title": "正常的一条", "url": "https://example.com/1"}
    _insert(store, "obj_g1", "ver_g1", json.dumps(good, ensure_ascii=False))
    _insert(store, "obj_b1", "ver_b1", "garbage")
    _insert(store, "obj_g2", "ver_g2", json.dumps({"title": "另一条"}, ensure_ascii=False))

    results = [
        store.get_version("obj_g1", "ver_g1"),
        store.get_version("obj_b1", "ver_b1"),
        store.get_version("obj_g2", "ver_g2"),
    ]
    assert results[0] == good
    assert results[1] is None
    assert results[2] == {"title": "另一条"}
