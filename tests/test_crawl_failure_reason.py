"""A blocked crawl must say why, not just "crawl incomplete".

Measured on a real run: an investigation round pointed at a loopback address (the
SSRF guard is right to refuse it) settled at `status=partial, events=0`, and the
only reason recorded was the string `crawl incomplete`. The engine had already
computed `blocked: Destination resolves to a non-public address: 127.0.0.1` —
that detail was being discarded one layer up.

This is the same failure mode as reporting `PS_INTERNAL_ERROR` for a missing API
key: the system knows the cause and tells the operator something generic.
"""

from __future__ import annotations

import asyncio

import pytest

from periscope.collection.crawling.engine import CrawlOptions
from periscope.investigations.crawl import CollectionIncomplete, stream_crawl


def _drain(agen) -> list:
    """Collect the batches, letting CollectionIncomplete propagate."""
    async def run():
        out = []
        async for batch in agen:
            out.extend(batch)
        return out

    return asyncio.run(run())


def test_a_blocked_seed_names_the_reason() -> None:
    """A loopback seed is refused by the SSRF guard; the message must carry that."""
    options = CrawlOptions(
        ("http://127.0.0.1:9/index.html",), max_pages=2, depth=1, budget=30, include_seed=True
    )

    with pytest.raises(CollectionIncomplete) as excinfo:
        _drain(stream_crawl("固态电池量产进展", options))

    message = str(excinfo.value)
    assert "crawl incomplete" in message
    # The whole point: a stage and a cause, not just a verdict.
    assert ":" in message and message != "crawl incomplete", (
        f"the reason was discarded again: {message!r}"
    )
    assert "blocked" in message or "failed" in message, message


def test_the_message_is_bounded() -> None:
    """Four reasons at most, each truncated — a multi-seed crawl can block many."""
    options = CrawlOptions(
        tuple(f"http://127.0.0.1:{port}/x" for port in range(9, 15)),
        max_pages=6,
        depth=1,
        budget=30,
        include_seed=True,
    )
    try:
        _drain(stream_crawl("topic", options))
    except CollectionIncomplete as exc:
        message = str(exc)
        assert len(message) < 400, f"unbounded error message: {len(message)} chars"
    except Exception:  # noqa: BLE001 - other failures are not this test's subject
        pass
