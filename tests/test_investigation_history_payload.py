"""Reopening a finished investigation must show what it collected.

The panel loads history exclusively through `GET /api/investigations/{id}`, and
that route returned round rows straight from `get_round()` — which reads only
`investigation_rounds`. Measured on a real round: 209 events and their evidence
were in the database, the detail payload listed the round with no `references`
and no evidence at all, so the history view was empty.

`references` are the pointers the panel needs before it can call
`/api/evidence/{object_id}?version=…`; without them it has nothing to ask for.

The fixtures write the version rows directly rather than driving
`EvidenceVersions.record_batch`: this test is about what the history payload
carries, not about how a version is created.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from src.corpus.store import Corpus

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


@pytest.fixture()
def store(scratch_path):
    from periscope.evidence.versions import EvidenceVersions
    from periscope.investigations.store import InvestigationStore

    corpus = Corpus(scratch_path / "inv.db")
    versions = EvidenceVersions(corpus)  # creates the evidence_* tables
    try:
        yield InvestigationStore(corpus), corpus, versions
    finally:
        corpus.close()


def _add_version(versions, object_id: str, version_id: str) -> None:
    with versions.conn:
        versions.conn.execute(
            "INSERT OR IGNORE INTO evidence_objects VALUES (?, ?, ?, ?)",
            (object_id, "rss", "article", f"https://example.com/{object_id}"),
        )
        versions.conn.execute(
            "INSERT OR IGNORE INTO evidence_versions VALUES (?, ?, ?)",
            (version_id, object_id, NOW.isoformat()),
        )


def test_a_finished_round_carries_its_evidence_references(store) -> None:
    """The regression: the history payload used to omit them entirely."""
    inv_store, _corpus, versions = store
    inv_id = inv_store.create("固态电池")
    round_id = inv_store.start_round(inv_id, "固态电池", "k1", options={"seeds": []})

    object_ids = [f"obj_probe{i}" for i in range(3)]
    for i, object_id in enumerate(object_ids):
        _add_version(versions, object_id, f"ver_probe{i}")
        inv_store.attach(round_id, object_id=object_id, version_id=f"ver_probe{i}")
    inv_store.finish_round(round_id, "completed")

    payload = inv_store.investigation(inv_id)

    assert payload is not None
    rounds = payload["rounds"]
    assert len(rounds) == 1
    record = rounds[0]
    assert record["id"] == round_id
    assert record["status"] == "completed"

    refs = record.get("references")
    assert refs, "the round carried no evidence references, so history would be empty"
    assert len(refs) == 3, f"expected 3 references, got {len(refs)}"
    assert {r["object_id"] for r in refs} == set(object_ids)


def test_the_payload_summarises_events_instead_of_embedding_them(store) -> None:
    """Events are paged by the live endpoint; this one must not grow with them."""
    inv_store, _corpus, versions = store
    inv_id = inv_store.create("q")
    round_id = inv_store.start_round(inv_id, "q", "k1")

    for i in range(2):
        _add_version(versions, f"obj_e{i}", f"ver_e{i}")
        inv_store.attach(round_id, object_id=f"obj_e{i}", version_id=f"ver_e{i}")

    record = inv_store.investigation(inv_id)["rounds"][0]
    assert record.get("event_count") == 2, (
        f"event_count should summarise the round, got {record.get('event_count')}"
    )
    assert "events" not in record, (
        "the detail payload embeds every event; that grows with collection size "
        "and duplicates what /api/investigation-rounds/{id} already pages"
    )


def test_a_round_with_no_evidence_reports_an_empty_list_not_missing(store) -> None:
    """Absent and empty must be distinguishable by the client."""
    inv_store, _corpus, _versions = store
    inv_id = inv_store.create("q")
    inv_store.start_round(inv_id, "q", "k1")

    record = inv_store.investigation(inv_id)["rounds"][0]
    assert record.get("references") == []
    assert record.get("event_count") == 0


def test_the_payload_is_json_serialisable(store) -> None:
    """It goes over HTTP; a sqlite Row would break the route."""
    inv_store, _corpus, versions = store
    inv_id = inv_store.create("q")
    round_id = inv_store.start_round(inv_id, "q", "k1")
    _add_version(versions, "obj_j", "ver_j")
    inv_store.attach(round_id, object_id="obj_j", version_id="ver_j")

    payload = inv_store.investigation(inv_id)
    json.dumps(payload)  # raises TypeError if anything sqlite-specific leaked
