"""Perplexity-style answer for a topic run: one prompt, inline [n] citations.

The investigation flow already has `EvidenceAnswerer`, but it is built around
versioned snapshots in the corpus and an investigation round. A CLI topic run has
neither: its rows live in the run shard, not in evidence_versions. This module
answers from rows directly, which is the whole reason it exists rather than
reusing that class.

It refuses to invent: when no row carries enough text, it returns
`evidence_insufficient` instead of a confident sentence, and when the model cites
a number it was not given, that citation is stripped rather than printed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, List, Sequence

#: Below this many characters of usable text, an answer would be guesswork.
MIN_BODY_CHARS = 80

#: How much of each row to show the model. Enough to hold a date or a figure.
EXCERPT_CHARS = 1200

SYSTEM = """你用给定证据回答用户的问题。规则：
1. 只使用证据，不得引入外部知识。
2. 行内引用写成 [1]、[2]，编号必须来自证据的 n 字段，不得编造编号。
3. 先直接回答，再补关键细节；用简体中文，2-3 段连续文字，不要标题和列表符号。
4. 只有证据之间真的给出不同说法时才指出冲突，并且要说明具体是哪一条和哪一条不同。
   证据相互一致时，不得使用"表述不一致""存在分歧""说法矛盾""口径不一"这类措辞——
   编造冲突比漏掉冲突危害更大。
5. 证据没有提到的内容，直接说"证据未涉及"，不要推测，也不要用常识补全。
6. 不要复述问题，不要写"根据证据"这类开场。"""

#: Phrases that assert a conflict. When the evidence agrees, an answer containing
#: any of these is describing a disagreement the sources do not have.
CONFLICT_MARKERS = (
    "表述不一致", "存在分歧", "说法矛盾", "口径不一", "口径存在差异",
    "说法不一", "相互矛盾", "彼此矛盾", "存在冲突", "存在出入",
)


@dataclass
class Answer:
    status: str
    text: str = ""
    reason: str = ""
    citations: List[dict] = field(default_factory=list)


def _excerpt(row: dict[str, Any]) -> str:
    """The readable text of a row, preferring a real body over a snippet."""
    for key in ("body", "text"):
        value = (row.get(key) or "").strip()
        if len(value) >= MIN_BODY_CHARS:
            return re.sub(r"\s+", " ", value)[:EXCERPT_CHARS]
    return ""


def build_evidence(rows: Sequence[dict[str, Any]], limit: int = 8) -> list[dict]:
    """Number the rows that have something to quote, in rank order.

    Rows with only a title are skipped rather than included as empty evidence: a
    citation pointing at nothing is worse than one fewer source.
    """
    evidence = []
    for row in rows:
        text = _excerpt(row)
        if not text:
            continue
        evidence.append({
            "n": len(evidence) + 1,
            "title": str(row.get("title") or "")[:200],
            "source": str(row.get("publisher") or row.get("source") or ""),
            "date": str(row.get("date") or "")[:10],
            "url": str(row.get("url") or ""),
            "text": text,
        })
        if len(evidence) >= limit:
            break
    return evidence


def _prompt(question: str, evidence: list[dict]) -> str:
    payload = [
        {k: e[k] for k in ("n", "title", "source", "date", "text")}
        for e in evidence
    ]
    return f"问题：{question}\n\n证据（JSON）：\n{json.dumps(payload, ensure_ascii=False)}"


def _strip_unknown_citations(text: str, allowed: set[int]) -> tuple[str, list[int]]:
    """Remove [n] markers the model invented, and report what was removed."""
    removed: list[int] = []

    def replace(match: re.Match) -> str:
        number = int(match.group(1))
        if number in allowed:
            return match.group(0)
        removed.append(number)
        return ""

    cleaned = re.sub(r"\[(\d+)\]", replace, text)
    # `[1]` removal can leave a stray space before punctuation.
    cleaned = re.sub(r"\s+([，。；：、])", r"\1", cleaned)
    return cleaned, removed


async def answer_question(
    client: Any, question: str, rows: Sequence[dict[str, Any]], *,
    limit: int = 8,
) -> Answer:
    """Ask the model to answer from `rows`, or explain why it cannot."""
    evidence = build_evidence(rows, limit=limit)
    if not evidence:
        return Answer(
            status="evidence_insufficient",
            reason="没有可引用的正文（命中的条目只有标题或过短）",
        )

    raw = await client.complete(system=SYSTEM, user=_prompt(question, evidence))
    text = (raw or "").strip()
    if not text:
        return Answer(status="empty", reason="模型返回空答案", citations=evidence)

    allowed = {e["n"] for e in evidence}
    text, removed = _strip_unknown_citations(text, allowed)
    used = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text)})

    reason = ""
    if removed:
        reason = "模型引用了不存在的编号 %s，已移除" % sorted(set(removed))
    # A prompt rule alone does not guarantee it: measured once, the model wrote
    # "证据对确认环节的表述并不一致" over three sources that agreed. The words
    # are flagged here rather than deleted, because when the sources *do*
    # disagree that sentence is the most valuable line in the answer — the
    # reader, not this function, decides which case it is.
    conflicts = [marker for marker in CONFLICT_MARKERS if marker in text]
    if conflicts:
        reason = (reason + "；" if reason else "") + (
            "答案声称证据存在矛盾（%s），请对照下方来源核实" % "、".join(conflicts)
        )
    if not used:
        # An answer that cites nothing is still useful, but the reader must know
        # it is not anchored to a specific source.
        reason = (reason + "；" if reason else "") + "答案没有引用任何证据编号"

    # Renumber to 1..k over the cited subset. The model sees evidence numbered by
    # rank, so an answer that skips some produces [1][2][3][5][6][7] — and a
    # source list with holes reads as "four entries were dropped", which is the
    # opposite of what happened. The mapping is applied to the text and the list
    # together so they always agree.
    if used:
        remap = {old: new for new, old in enumerate(used, start=1)}

        def renumber(match: re.Match) -> str:
            return "[%d]" % remap[int(match.group(1))]

        text = re.sub(r"\[(\d+)\]", renumber, text)
        cited = [dict(e, n=remap[e["n"]]) for e in evidence if e["n"] in remap]
    else:
        cited = evidence

    return Answer(
        status="completed" if used else "unverified",
        text=text,
        reason=reason,
        citations=cited,
    )


def render_text(question: str, answer: Answer) -> str:
    """The terminal block: answer first, then the sources it used."""
    lines = ["=" * 94, "问题：%s" % question, "=" * 94, ""]

    if answer.status != "completed" and not answer.text:
        lines.append("  （%s）%s" % (answer.status, answer.reason))
        return "\n".join(lines)

    lines.append("  " + answer.text.replace("\n\n", "\n\n  "))
    lines.append("")

    if answer.citations:
        lines.append("  " + "-" * 88)
        lines.append("  来源：")
        for entry in answer.citations:
            head = "  [%d] %s" % (entry["n"], entry["title"])
            meta = " · ".join(x for x in (entry["source"], entry["date"]) if x)
            lines.append(head[:100])
            if meta:
                lines.append("       " + meta)
            if entry["url"]:
                lines.append("       " + entry["url"])
    if answer.reason:
        lines.append("")
        lines.append("  注意: " + answer.reason)
    return "\n".join(lines)


async def answer_question_streaming(
    client: Any, question: str, rows: Sequence[dict[str, Any]], *, limit: int = 8,
    on_piece: Any = None,
) -> Answer:
    """Same contract as `answer_question`, but shows the text as it arrives.

    Falls back to the non-streaming call when the client has no
    `stream_complete` or when the stream errors after emitting nothing. A stream
    that fails *after* emitting keeps what it produced and is marked `truncated`,
    because dropping visible text the reader already saw is worse than admitting
    it is incomplete.
    """
    evidence = build_evidence(rows, limit=limit)
    if not evidence:
        return Answer(
            status="evidence_insufficient",
            reason="没有可引用的正文（命中的条目只有标题或过短）",
        )

    stream = getattr(client, "stream_complete", None)
    if stream is None or on_piece is None:
        return await answer_question(client, question, rows, limit=limit)

    prompt = _prompt(question, evidence)
    pieces: list[str] = []
    stream_error = None
    try:
        async for piece in stream(SYSTEM, prompt):
            pieces.append(piece)
            on_piece(piece)
    except Exception as exc:  # noqa: BLE001
        stream_error = exc

    text = "".join(pieces).strip()
    if not text:
        if stream_error is not None:
            raise stream_error
        return Answer(status="empty", reason="模型返回空答案", citations=evidence)

    allowed = {e["n"] for e in evidence}
    text, removed = _strip_unknown_citations(text, allowed)
    used = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text)})

    reason_bits = []
    if stream_error is not None:
        reason_bits.append("流式传输中断（%s），以上内容可能不完整" % type(stream_error).__name__)
    if removed:
        reason_bits.append("模型引用了不存在的编号 %s，已移除" % sorted(set(removed)))
    conflicts = [marker for marker in CONFLICT_MARKERS if marker in text]
    if conflicts:
        reason_bits.append("答案声称证据存在矛盾（%s），请对照下方来源核实" % "、".join(conflicts))
    if not used:
        reason_bits.append("答案没有引用任何证据编号")

    if used:
        remap = {old: new for new, old in enumerate(used, start=1)}
        text = re.sub(r"\[(\d+)\]", lambda m: "[%d]" % remap[int(m.group(1))], text)
        cited = [dict(e, n=remap[e["n"]]) for e in evidence if e["n"] in remap]
    else:
        cited = evidence

    status = "truncated" if stream_error is not None else (
        "completed" if used else "unverified"
    )
    return Answer(status=status, text=text, reason="；".join(reason_bits), citations=cited)
