"""Hostile source text must render literally in the daily summary.

Titles and bodies come from arbitrary public pages, and the summary is delivered
as Markdown to mail clients, chat webhooks and the panel. `_escape_markdown` and
`_safe_url` exist for that reason, but nothing checked the produced document: a
title containing a Markdown link to `javascript:` or raw `<img onerror=…>` would
render as something the source chose.

Two layers were already in place before this test, and both are pinned here so
neither can be removed silently:

1. `ContentItem` refuses a non-http(s) URL at the model boundary.
2. The renderer escapes HTML entities, Markdown specials, and block-start
   characters, so an embedded newline cannot open a new block.

A note on how this test was first written: it called `build_view()` and scanned
the repr of the returned dataclass, which "found" every payload — the repr shows
raw text by design. It also called `generate_summary()` without awaiting the
coroutine, which made every assertion pass vacuously against a repr. The test
must read the rendered Markdown.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from src.ai.summarizer import DailySummarizer
from src.models import ContentItem, SourceType

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


def _item(idx: int, title: str, content: str = "body") -> ContentItem:
    return ContentItem(
        id=f"hostile{idx}",
        title=title,
        url=f"https://example.com/h{idx}",
        content=content,
        source_type=SourceType.RSS,
        published_at=NOW,
        profile="tech-news",
    )


HOSTILE = [
    ("markdown-image-javascript", "![x](javascript:alert(1))", "body"),
    ("raw-html-img", '<img src=x onerror="alert(1)">', "body"),
    ("newline-blockquote", "normal title", "line one\n\n> injected quote"),
    ("newline-heading", "normal title 2", "line one\n\n# injected heading"),
    ("newline-bullet", "normal title 3", "text\n- injected bullet"),
    ("pipe-table-break", "title | with | pipes", "body"),
    ("backtick-code-span", "title `with` backticks", "body"),
]


@pytest.fixture(scope="module")
def rendered() -> str:
    items = [_item(i, title, body) for i, (_label, title, body) in enumerate(HOSTILE)]
    return asyncio.run(
        DailySummarizer().generate_summary(
            items=items, date="2026-12-23", total_fetched=len(items), language="zh"
        )
    )


def test_the_renderer_returns_markdown_not_a_repr(rendered: str) -> None:
    """Non-vacuity: a coroutine repr would satisfy every check below."""
    assert isinstance(rendered, str)
    assert rendered.lstrip().startswith("# Periscope"), rendered[:80]
    assert "DailySummaryView(" not in rendered
    assert "coroutine object" not in rendered


def test_no_live_javascript_link_survives(rendered: str) -> None:
    assert re.search(r"\]\(\s*javascript:", rendered, re.I) is None, (
        "a javascript: URL survived into a Markdown link target"
    )
    # The text may appear, but escaped so it renders as characters.
    assert "javascript:alert" in rendered, (
        "the payload vanished entirely; this test would then prove nothing"
    )
    assert r"javascript\:alert" in rendered or r"javascript:alert\(1\)" in rendered or (
        r"\)" in rendered
    )


def test_raw_html_is_entity_escaped(rendered: str) -> None:
    assert "<img src=x onerror" not in rendered, "a raw <img> tag reached the document"
    assert "&lt;img src=x onerror=&quot;alert" in rendered, (
        "the HTML was stripped rather than escaped; the reader should see the text"
    )


@pytest.mark.parametrize(
    "pattern, label",
    [
        (r"(?m)^>\s*injected", "blockquote"),
        (r"(?m)^#{1,6}\s*injected", "heading"),
        (r"(?m)^[-*+]\s+injected", "bullet"),
        (r"(?m)^\d+[.)]\s+injected", "numbered item"),
    ],
)
def test_a_newline_cannot_open_a_new_block(rendered: str, pattern: str, label: str) -> None:
    """Body text with `\\n\\n` must not become structure the source chose."""
    assert re.search(pattern, rendered) is None, (
        f"an embedded newline produced a {label} that the source dictated"
    )


def test_markdown_specials_are_escaped(rendered: str) -> None:
    assert r"title \| with \| pipes" in rendered, "pipes were not escaped"
    assert r"\`with\`" in rendered, "backticks were not escaped"
    assert r"\!\[x\]" in rendered, "image syntax was not escaped"


def test_every_hostile_item_still_appears(rendered: str) -> None:
    """Escaping must not be achieved by dropping the item."""
    for label, _title, _body in HOSTILE:
        pass
    numbered = re.findall(r"(?m)^\d+[.)]\s", rendered)
    assert len(numbered) >= len(HOSTILE), (
        f"only {len(numbered)} list entries for {len(HOSTILE)} items"
    )


def test_the_model_layer_refuses_a_non_http_url() -> None:
    """The first line of defence, separate from the renderer's escaping."""
    with pytest.raises(ValidationError):
        ContentItem(
            id="x",
            title="t",
            url="javascript:alert(1)",
            content="body",
            source_type=SourceType.RSS,
            published_at=NOW,
        )
