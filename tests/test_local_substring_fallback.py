"""A whole-sentence CJK question must still find rows.

Measured on a real corpus of 8 ingested items:

    '2027考研报名时间'  -> terms ['2027', '考研报名时间'] -> 0 rows
    '2027考研'          -> terms ['2027', '考研']         -> 8 rows
    '报名时间'           -> terms ['报名时间']             -> 6 rows

The eighth row was not missing: the query was one long CJK run that no document
contains verbatim, so the AND match found nothing. The fix is a substring
fallback *inside* `search`, used only when the exact terms miss — adding the
windows to the term list instead would make the AND stricter, which was the
first attempt and it kept returning 0.

The second half of the bug is the count: `local_lookup` numbers hits with its own
FTS COUNT, so once `search` used a fallback the summary read "共 7 条 … 本地 0 条".
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.corpus.store import Corpus
from src.models import ContentItem, SourceType

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)

TITLES = [
    "2027年全国硕士研究生招生考试公告",
    "2027年考研时间定了 正式报名10月15日开始 初试12月19日开考",
    "2027年研考生注意！10月9日起网上预报名启动",
    "教育部部署2027年全国硕士研究生考试招生工作",
]
BODY = "2027年全国硕士研究生招生考试网上报名时间为2026年10月15日至10月24日。" * 12


@pytest.fixture()
def corpus(scratch_path, monkeypatch):
    from periscope.search import local as corpus_search

    db_path = scratch_path / "corpus.db"
    c = Corpus(db_path)
    try:
        c.add_items([
            ContentItem(
                id=f"kaoyan{i}", title=t, url=f"https://example.com/{i}",
                content=BODY, source_type=SourceType.RSS, published_at=NOW,
                author="教育部",
            )
            for i, t in enumerate(TITLES)
        ])
    finally:
        c.close()
    # `monkeypatch.setattr` restores the module constant afterwards. Assigning
    # it directly left every later test pointed at a deleted scratch database —
    # the whole `test_retrieval_quality.py` module errored with "unable to open
    # database file" because of it.
    monkeypatch.setattr(corpus_search, "CORPUS", db_path)
    return db_path


def _search(db_path, query: str, limit: int = 8):
    from periscope.search import local as corpus_search

    db = corpus_search.connect()
    try:
        return corpus_search.search(db, query, limit)
    finally:
        db.close()


def test_a_short_query_finds_the_rows(corpus) -> None:
    """Baseline: the exact-term path was never the problem."""
    rows, _ = _search(corpus, "2027考研")
    assert len(rows) == len(TITLES)


def test_a_whole_sentence_cjk_query_still_finds_rows(corpus) -> None:
    """The regression: one long run, no verbatim document, zero rows."""
    rows, note = _search(corpus, "2027考研报名时间")
    assert len(rows) == len(TITLES), (
        f"a whole-sentence query found {len(rows)} of {len(TITLES)} rows; "
        f"note={note!r}"
    )
    assert "子串" in note, f"the fallback did not run or did not say so: {note!r}"


def test_the_fallback_does_not_fire_when_the_exact_terms_hit(corpus) -> None:
    """It is a fallback, not a second pass that would blur the ranking."""
    _, note = _search(corpus, "2027考研")
    assert "子串" not in note, note


def test_subterms_are_windows_longest_first() -> None:
    from periscope.search.local import _subterms

    pieces = _subterms("考研报名时间")
    assert pieces[0] == "考研报", pieces          # 3-char windows first
    assert len(pieces) == len(set(pieces)), "duplicates in the window list"
    assert all(len(p) in (2, 3) for p in pieces)
    # A term no longer than the smallest window has nothing to subdivide.
    assert _subterms("考研") == []
    assert _subterms("报名") == []


def test_the_local_count_agrees_with_the_rows_it_returns(corpus, monkeypatch) -> None:
    """`共 N 条 … 本地 M 条` must not contradict itself."""
    from periscope.topics import layers

    monkeypatch.setattr(layers.corpus_search, "CORPUS", corpus)
    rows, total = layers.local_lookup("2027考研报名时间", 8)

    assert rows, "the fixture should be findable"
    assert total == len(rows), (
        f"reported {total} hits but returned {len(rows)} rows; the fallback ran "
        "inside search() while the count stayed on the exact-term path"
    )
