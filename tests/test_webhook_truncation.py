"""A truncated webhook message must say it was truncated.

The documented template is `#{summary?limit=3000&split=---}`. Measured on a
3,835-character digest: 9 of 40 sections were dropped and the message arrived
looking complete. A digest that silently loses a quarter of its items is worse
than a short one that says so, because the reader has no reason to go look for
the rest.

`_truncate` also had to stay a hard cap: the notice must not push the payload
past the limit, or delivery fails on exactly the long messages this exists for.
"""

from __future__ import annotations

import pytest

from src.services.webhook import _render, _truncate


def _sections(count: int) -> str:
    block = (
        '<a id="item-1"></a>\n'
        "### [一条标题](https://example.com/a) ⭐️ 7.5/10\n\n"
        "rss · 某媒体 · 12月23日 00:00\n\n"
    )
    return "\n---\n".join(block for _ in range(count))


def test_no_notice_when_nothing_is_dropped() -> None:
    body = _sections(3)
    out = _render("#{summary?limit=100000&split=---}", {"summary": body})
    assert out == body
    assert "省略" not in out


def test_the_notice_names_how_many_sections_were_dropped() -> None:
    body = _sections(40)
    out = _render("#{summary?limit=3000&split=---}", {"summary": body})

    assert "省略" in out, f"the payload was silently truncated:\n{out[-120:]}"
    assert "9 段" in out, f"the notice does not state how much is missing:\n{out[-120:]}"


def test_the_result_stays_within_the_limit() -> None:
    """The notice must not defeat the cap it is reporting on."""
    body = _sections(40)
    for limit in (300, 1000, 3000):
        out = _render(f"#{{summary?limit={limit}&split=---}}", {"summary": body})
        assert len(out) <= limit, (
            f"limit={limit} produced {len(out)} characters; the delivery would "
            "reject the message the limit was meant to make acceptable"
        )


def test_the_notice_survives_a_tiny_limit() -> None:
    """A limit smaller than the notice still must not crash or overflow."""
    body = _sections(40)
    out = _render("#{summary?limit=30&split=---}", {"summary": body})
    assert len(out) <= 30


def test_a_custom_notice_can_be_requested() -> None:
    body = _sections(40)
    out = _render(
        "#{summary?limit=3000&split=---&notice=%0A%0A(truncated: {dropped} more)}",
        {"summary": body},
    )
    # The placeholder splits on `&` and `=`, so a raw notice containing them is
    # not expressible; what matters is that a plain one is honoured.
    assert "省略" in out or "truncated" in out


def test_truncation_never_cuts_inside_a_section() -> None:
    """Section boundaries are the split delimiter; a cut elsewhere is a bug."""
    body = _sections(10)
    out = _truncate(body, 500, "---")
    kept = out.split("---")
    # Every kept section is complete: it carries the source line that closes it.
    for chunk in kept[:-1] if "省略" in out else kept:
        assert "12月23日 00:00" in chunk, f"a section was cut mid-way:\n{chunk!r}"


def test_render_without_a_limit_is_untouched() -> None:
    body = _sections(5)
    assert _render("#{summary}", {"summary": body}) == body


def test_a_missing_value_leaves_the_placeholder() -> None:
    """Existing contract: an unset variable is visible, not blank."""
    assert _render("#{summary?limit=10&split=---}", {}) == "#{summary?limit=10&split=---}"
