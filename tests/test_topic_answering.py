"""The Perplexity-style answer must stay anchored, honest and well-formed.

What this pins, in order of how badly it would hurt a reader:

1. A citation number that points at nothing must never reach the document.
   The model sees evidence numbered by rank, so it can cite [9] while given
   eight rows, or cite nothing at all.
2. The citation list must have no gaps. An answer citing [1][2][3][5][6][7]
   once produced a source list with holes, which reads as "four entries were
   dropped" — the opposite of what happened.
3. No usable body means no answer. `evidence_insufficient` is the honest reply;
   a confident sentence assembled from titles alone is not.
4. A failed model call must not swallow the results that were successfully
   collected — the CLI prints them below the note.
"""

from __future__ import annotations

import asyncio
import re

import pytest

from src.ai.answering import (
    Answer,
    _excerpt,
    _prompt,
    _strip_unknown_citations,
    answer_question,
    build_evidence,
    render_text,
)


def _row(n: int, title: str = "", body: str = "", **extra) -> dict:
    row = {"title": title or f"标题 {n}", "url": f"https://example.com/{n}",
           "publisher": f"site{n}.com", "date": "2026-12-20"}
    if body:
        row["body"] = body
    row.update(extra)
    return row


LONG = "2027年考研初试时间为2026年12月19日至20日，报名人数347万。" * 3


def test_only_rows_with_a_real_body_become_evidence() -> None:
    rows = [_row(1, body=LONG), _row(2), _row(3, body="太短")]
    evidence = build_evidence(rows)
    assert [e["n"] for e in evidence] == [1], (
        "a row with no usable body was numbered as evidence"
    )
    assert evidence[0]["text"].startswith("2027年考研初试时间")


def test_evidence_is_numbered_from_one_in_rank_order() -> None:
    rows = [_row(i, body=LONG) for i in range(5)]
    evidence = build_evidence(rows, limit=3)
    assert [e["n"] for e in evidence] == [1, 2, 3]
    assert [e["url"] for e in evidence] == [f"https://example.com/{i}" for i in range(3)]


def test_the_prompt_carries_the_question_and_the_evidence() -> None:
    evidence = build_evidence([_row(1, body=LONG)])
    prompt = _prompt("2027考研时间", evidence)
    assert "2027考研时间" in prompt
    assert '"n": 1' in prompt
    # The reader-facing fields travel; the raw row shape does not.
    assert '"url"' not in prompt


@pytest.mark.parametrize(
    "text, allowed, expect_removed",
    [
        ("答案[1][2]", {1, 2}, []),
        ("答案[1][9]", {1, 2}, [9]),
        ("答案[99]", {1}, [99]),
        ("没有引用", {1}, []),
    ],
)
def test_invented_citation_numbers_are_stripped(text, allowed, expect_removed) -> None:
    cleaned, removed = _strip_unknown_citations(text, allowed)
    assert sorted(set(removed)) == sorted(set(expect_removed))
    for number in expect_removed:
        assert f"[{number}]" not in cleaned


def test_stripping_does_not_leave_a_dangling_space_before_punctuation() -> None:
    cleaned, _ = _strip_unknown_citations("时间是十二月[9]。", {1})
    assert " 。" not in cleaned
    assert cleaned.endswith("。")


class _FakeClient:
    """Returns a scripted reply, so the tests never touch a model."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls = 0

    async def complete(self, system: str, user: str, **kwargs) -> str:
        self.calls += 1
        return self.reply


def _ask(reply: str, rows=None, question: str = "2027考研"):
    rows = rows if rows is not None else [_row(1, body=LONG), _row(2, body=LONG)]
    return asyncio.run(answer_question(_FakeClient(reply), question, rows))


def test_a_gap_in_the_model_citations_is_closed_in_the_list() -> None:
    """The measured defect: [1][2][3][5][6][7] once produced a gapped list."""
    rows = [_row(i, body=LONG) for i in range(1, 9)]
    answer = _ask("结论一[1][2]。结论二[5][7]。", rows=rows)

    body_numbers = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer.text)})
    assert body_numbers == [1, 2, 3, 4], body_numbers
    assert [c["n"] for c in answer.citations] == [1, 2, 3, 4], (
        "the source list has holes again; the body and the list must agree"
    )
    # The renumbered entries still point at the rows the model actually used.
    assert answer.citations[0]["url"] == "https://example.com/1"
    assert answer.citations[2]["url"] == "https://example.com/5"
    assert answer.citations[3]["url"] == "https://example.com/7"


def test_an_answer_citing_nothing_is_marked_unverified() -> None:
    answer = _ask("这个说法没有出处。")
    assert answer.status == "unverified"
    assert "没有引用任何证据编号" in answer.reason


def test_an_invented_number_is_reported_to_the_reader() -> None:
    answer = _ask("结论[1]，另一说[42]。")
    assert "[42]" not in answer.text
    assert "42" in answer.reason, answer.reason
    assert answer.status == "completed"


def test_no_usable_body_means_no_answer() -> None:
    answer = asyncio.run(answer_question(_FakeClient("编的"), "问题", [_row(1), _row(2)]))
    assert answer.status == "evidence_insufficient"
    assert answer.text == ""
    assert "没有可引用的正文" in answer.reason


def test_an_empty_model_reply_is_not_presented_as_an_answer() -> None:
    answer = _ask("   ")
    assert answer.status == "empty"
    assert answer.text == ""


def test_the_rendered_block_leads_with_the_answer_and_lists_sources() -> None:
    answer = _ask("2027年考研初试在12月19日至20日[1]。")
    rendered = render_text("2027考研", answer)

    body_at = rendered.index("2027年考研初试在12月19日至20日")
    source_at = rendered.index("来源：")
    assert body_at < source_at, "the sources must come after the answer"
    assert "[1] 标题 1" in rendered
    assert "example.com/1" in rendered


def test_an_insufficient_answer_renders_its_reason_not_a_blank() -> None:
    rendered = render_text("q", Answer(status="evidence_insufficient",
                                       reason="没有可引用的正文（命中的条目只有标题或过短）"))
    assert "没有可引用的正文" in rendered
