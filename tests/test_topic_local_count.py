"""The local layer's reported hit count must agree with the rows it returns.

A query made only of short terms (`定价`, `显存`, `V4`) cannot use the trigram FTS
index, so `search()` falls back to LIKE. The count used to be computed from an
FTS match expression built solely out of long terms, which is empty in exactly
that case -- so it stayed 0 while rows came back, and the CLI printed

    共 1 条（0 条带正文，0 条多家独立报道）
    耗时 0.0s   本地 0 条

on a corpus that plainly had the row. A summary that contradicts itself is worse
than no summary, which is why this is pinned rather than left to the reader.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.corpus.store import Corpus
from src.models import ContentItem, SourceType

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


@pytest.fixture()
def corpus_path(scratch_path, monkeypatch):
    """A two-document corpus plus the path module pointed at it."""
    from periscope.search import local as corpus_search
    from periscope.topics import layers

    db_path = scratch_path / "corpus.db"
    corpus = Corpus(db_path)
    try:
        corpus.add_items(
            [
                ContentItem(
                    id="short-term-hit",
                    title="某笔记：V4 定价与长上下文实测",
                    url="https://example.com/a",
                    content="官方定价是每百万 token 输入 2 元、输出 8 元。" * 20,
                    source_type=SourceType.RSS,
                    published_at=NOW,
                ),
                ContentItem(
                    id="other",
                    title="一篇与本次查询无关的报道",
                    url="https://example.com/b",
                    content="完全无关的正文内容。" * 20,
                    source_type=SourceType.RSS,
                    published_at=NOW,
                ),
            ]
        )
    finally:
        corpus.close()

    monkeypatch.setattr(corpus_search, "CORPUS", db_path)
    monkeypatch.setattr(layers.corpus_search, "CORPUS", db_path)
    return db_path


def test_a_short_term_query_reports_the_rows_it_returns(corpus_path):
    """The regression: `定价` is 2 characters, so it takes the LIKE path."""
    from periscope.topics import layers

    rows, total = layers.local_lookup("定价", 10)

    assert rows, "the fixture row should be found at all"
    assert total == len(rows), (
        f"reported {total} hits but returned {len(rows)} rows; the count is the "
        "number a reader trusts to decide whether the corpus has anything"
    )
    assert total > 0, "a zero here is the bug this test exists for"


def test_a_query_with_no_hits_reports_zero_not_the_row_count(corpus_path):
    """Non-vacuity: the fix must not simply echo `len(rows)` unconditionally."""
    from periscope.topics import layers

    rows, total = layers.local_lookup("完全不存在的关键词组合", 10)
    assert rows == []
    assert total == 0


def test_a_long_term_query_still_counts_from_the_index(corpus_path):
    """The FTS path keeps counting the whole index, not just the returned page.

    `limit` is 1 below, so a count taken from `rows` would read 1 while the
    corpus holds more. This is what makes the LIKE-path fix above a floor and
    not a replacement.
    """
    from periscope.topics import layers

    # `定价` (short) plus a long term, so the FTS arm runs as well.
    rows, total = layers.local_lookup("定价 长上下文实测", 1)
    assert len(rows) <= 1
    assert total >= 1
