"""An answer must not invent a disagreement between sources that agree.

Measured: three sources all stated the same registration window, and the answer
still contained "证据对确认环节的表述并不一致". That sentence is the most useful
thing in an answer when the sources *do* differ — and the most damaging when they
do not, because the reader cannot tell which case they are in.

Two layers, tested separately:

* the prompt forbids the phrasing unless the sources actually differ;
* the code flags the phrasing so the reader is told to check, without deleting a
  sentence that may be correct.
"""

from __future__ import annotations

import asyncio

import pytest

from src.ai.answering import (
    CONFLICT_MARKERS,
    SYSTEM,
    answer_question,
    build_evidence,
)

LONG = "2027年考研网上报名时间为2026年10月15日至10月24日，预报名为10月9日至10月12日。" * 3


def _row(n: int, body: str = LONG) -> dict:
    return {
        "title": f"来源 {n}",
        "url": f"https://example.com/{n}",
        "publisher": f"site{n}.com",
        "date": "2026-09-24",
        "body": body,
    }


class _Client:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.seen_system = ""

    async def complete(self, system: str, user: str, **kwargs) -> str:
        self.seen_system = system
        return self.reply


def _ask(reply: str):
    rows = [_row(1), _row(2), _row(3)]
    client = _Client(reply)
    answer = asyncio.run(answer_question(client, "2027考研报名时间", rows))
    return answer, client


def test_the_prompt_forbids_inventing_a_conflict() -> None:
    """The rule has to be in the system prompt, or the model defaults to hedging."""
    assert "编造冲突" in SYSTEM, (
        "the system prompt no longer warns that a fabricated conflict is worse "
        "than a missed one"
    )
    # And it must still permit a real one, with specifics.
    assert "真的给出不同说法" in SYSTEM
    assert "哪一条和哪一条不同" in SYSTEM


def test_the_prompt_forbids_filling_gaps_from_general_knowledge() -> None:
    assert "证据未涉及" in SYSTEM, (
        "without this the model completes missing facts from its own knowledge "
        "and the answer stops being traceable to the sources"
    )


@pytest.mark.parametrize("marker", CONFLICT_MARKERS)
def test_a_declared_conflict_is_flagged_to_the_reader(marker: str) -> None:
    answer, _ = _ask(f"报名时间是10月15日[1]，但{marker}。")

    assert marker in answer.text, "the sentence was deleted; a real conflict is useful"
    assert "请对照下方来源核实" in answer.reason, answer.reason
    assert marker in answer.reason


def test_an_answer_without_conflict_wording_is_not_flagged() -> None:
    answer, _ = _ask("网上报名时间为2026年10月15日至10月24日[1][2]。")

    assert "请对照下方来源核实" not in answer.reason
    assert answer.status == "completed"


def test_the_prompt_reaches_the_model() -> None:
    """Non-vacuity: the assertions above mean nothing if SYSTEM is never sent."""
    _, client = _ask("答案[1]。")
    assert "编造冲突" in client.seen_system


def test_evidence_that_agrees_produces_no_invented_conflict() -> None:
    """All three rows state the same window; the answer must not manufacture doubt.

    This runs against a scripted model, so what it proves is that the *system*
    does not add such a sentence itself — the prompt is what stops the model.
    """
    rows = [_row(i) for i in (1, 2, 3)]
    evidence = build_evidence(rows)
    assert len(evidence) == 3
    # Every row carries the identical claim, so a "sources disagree" sentence
    # would have nothing to point at.
    texts = {e["text"] for e in evidence}
    assert len(texts) == 1, "the fixture is supposed to be unanimous"

    answer, _ = _ask("网上报名时间为2026年10月15日至10月24日[1][2][3]。")
    assert not any(marker in answer.text for marker in CONFLICT_MARKERS)
