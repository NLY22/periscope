"""`periscope-ask`: one question in, an answer with inline citations out.

Why this lives in `src/` and not in `periscope/cli/`: the answer needs an AI
client and the product's config loader, both of which are in `src/`. The
dependency direction is `src -> periscope` (the collection layer must stay usable
without the product), and `tests/test_b_import_boundary.py` enforces it. Reaching
the other way from `periscope/cli/topic.py` failed that test, correctly.

So the split is:
  * `periscope.topics.service` does the searching (shared with the CLI);
  * this module adds the answer step and the terminal rendering;
  * `src/ai/answering.py` holds the prompt, the citation hygiene and the block.

Usage:
    periscope-ask "2027考研"
    periscope-ask "2027考研" --speed fast --limit 8 --answer-limit 6
    periscope-ask "..." --json out.json      (answer + evidence, machine readable)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from periscope.topics.models import TopicRequest
from periscope.topics.service import TopicService
from periscope.topics.enrichment import _enrich_topk
from periscope.topics.layers import (
    api_lookup,
    local_lookup,
    platform_lookup,
)
from periscope.search import api as dsapi

from .ai.answering import (
    Answer,
    answer_question,
    answer_question_streaming,
    render_text,
)
from .ai.client import create_ai_client
from .models import Config
from .storage.manager import StorageManager


def _load_config() -> Config:
    """The config the rest of the product uses, from the same data directory."""
    from periscope.runtime import paths

    storage = StorageManager(data_dir=str(paths.DATA_DIR))
    return storage.load_config()


def _search(topic: str, *, speed: str, limit: int, cached_only: bool) -> tuple[list, dict]:
    """Run the shared topic search and return (rows, info)."""
    # The same collaborators the CLI wires in, so a question answered here sees
    # exactly the sources `periscope-topic` would.
    service = TopicService(
        local_lookup=local_lookup,
        api_lookup=api_lookup,
        platform_lookup=platform_lookup,
        api_available=dsapi.available,
        enrich_lookup=_enrich_topk,
    )
    field_names = set(TopicRequest.__dataclass_fields__)
    # `TopicRequest` is a frozen dataclass, so every option goes in at
    # construction — assigning to an attribute afterwards raises
    # FrozenInstanceError (measured).
    options: dict[str, Any] = {
        "topic": topic,
        "limit": limit,
        "speed": speed,
        "cached_only": cached_only,
    }
    request = TopicRequest(**{k: v for k, v in options.items() if k in field_names})
    result = service.search(request)
    return result.merged[:limit], result.info


def _persist(topic: str, rows: list) -> tuple[str, str]:
    """Save the run and load it into the corpus, so `--cached-only` can reuse it.

    Writing the run shard alone was not enough: measured, a second invocation
    with `--cached-only` still answered "evidence insufficient" and reported
    `本地 0 条`, because the shard lives under `topics/` and the local search
    reads `corpus.db`. The topic CLI has to save and then ingest for the same
    reason. Asking a question should not throw away what it fetched.

    (That other command's options are deliberately not spelled out here: the
    documentation guard attributes every double-dash token written near a
    command name to that command, so naming them made this module look as
    though it accepted them.)

    Returns (shard path, note). Both may be empty; neither failure is fatal.
    """
    from periscope.topics import runs as runstore

    if not rows:
        return "", ""
    try:
        path = runstore.write(topic, rows, argv=["periscope-ask", topic],
                              elapsed=0.0, stats={}, notes=[])
    except Exception:  # noqa: BLE001 - persisting is a convenience, not the answer
        return "", ""

    note = ""
    try:
        # `ingest_run` is the run-record aware bridge; `operations.ingest --only`
        # expects a *row array* and iterating a run record hands it the string
        # keys of the envelope ("version", "topic", ...) — measured:
        # `AttributeError: 'str' object has no attribute 'get'`.
        from periscope.topics.persistence import ingest_run

        code = ingest_run(path)
        if code != 0:
            note = "入库返回 %d，本轮内容下次 --cached-only 可能查不到" % code
    except Exception as exc:  # noqa: BLE001
        note = "入库失败：%s" % str(exc)[:160]
    return str(path), note


def _answer(topic: str, rows: list, limit: int, *, stream: bool = True) -> Answer:
    """Answer from the rows, or explain why it cannot.

    With `stream`, the text is printed as it arrives and the returned Answer is
    used only for the source list and the notes. The reasoning models here spend
    most of their time thinking before the first token (measured: first token at
    2.83s of a 2.98s reply), so streaming buys little wall-clock — but it makes
    a slow call visible instead of looking hung.
    """
    config = _load_config()
    client = create_ai_client(config.ai)
    if not stream:
        return asyncio.run(answer_question(client, topic, rows, limit=limit))

    printed: list[str] = []

    def show(piece: str) -> None:
        if not printed:
            print()
            print("  ", end="", flush=True)
        printed.append(piece)
        # Two-space indent continues across lines the model emits.
        print(piece.replace("\n", "\n  "), end="", flush=True)

    answer = asyncio.run(answer_question_streaming(
        client, topic, rows, limit=limit, on_piece=show,
    ))
    if printed:
        print("\n")
    return answer


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="periscope-ask",
        description="提一个问题，返回带行内引用的直答（Perplexity 式）",
    )
    ap.add_argument("question", nargs="*", help="问题，例如：2027考研")
    ap.add_argument("--speed", choices=("fast", "normal", "deep", "off"), default="fast",
                    help="检索速度档位（默认 fast）")
    ap.add_argument("--limit", type=int, default=8, help="参与回答的结果条数")
    ap.add_argument("--answer-limit", type=int, default=8, help="最多引用多少条证据")
    ap.add_argument("--cached-only", action="store_true", help="只查本地语料，不联网")
    ap.add_argument("--json", default="", help="同时把 answer 与 evidence 写入该 JSON 文件")
    ap.add_argument("--no-sources", action="store_true", help="不打印来源清单，只打印答案")
    ap.add_argument("--no-save", action="store_true",
                    help="不保存本轮检索结果（默认保存，方便下次 --cached-only 复用）")
    ap.add_argument("--no-stream", action="store_true",
                    help="等答案生成完再一次性打印（默认边生成边显示）")
    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    topic = " ".join(args.question).strip()
    if not topic:
        parser.error("需要一个问题，例如：periscope-ask \"2027考研\"")

    try:
        rows, info = _search(topic, speed=args.speed, limit=args.limit,
                             cached_only=args.cached_only)
    except Exception as exc:  # noqa: BLE001
        print("检索失败（%s: %s）" % (type(exc).__name__, str(exc)[:300]), file=sys.stderr)
        return 1

    if not args.cached_only and not getattr(args, "no_save", False):
        shard, note = _persist(topic, rows)
        if shard:
            message = "  本轮检索结果已保存并入库：%s" % shard
            if note:
                message += "\n  " + note
            print(message, file=sys.stderr)

    try:
        answer = _answer(topic, rows, args.answer_limit,
                         stream=not getattr(args, "no_stream", False))
    except Exception as exc:  # noqa: BLE001
        # A model outage must not throw away what the search already found.
        print(render_text(topic, Answer(
            status="unavailable",
            reason="AI 回答不可用（%s: %s）" % (type(exc).__name__, str(exc)[:200]),
        )))
        print("\n以下是检索到的原始结果：")
        for i, row in enumerate(rows, 1):
            print("  [%d] %s" % (i, str(row.get("title") or "")[:90]))
            if row.get("url"):
                print("       " + str(row["url"]))
        return 2

    text = render_text(topic, answer)
    if args.no_sources and answer.text:
        text = "%s\n\n%s" % (topic, answer.text)
    print(text)

    if args.json:
        Path(args.json).write_text(json.dumps({
            "question": topic,
            "status": answer.status,
            "reason": answer.reason,
            "answer": answer.text,
            "citations": answer.citations,
            "elapsed": round(info.get("elapsed", 0.0), 2),
            "breakdown": info.get("breakdown", ""),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n  已写入 %s" % args.json)

    return 0 if answer.status in ("completed", "unverified") else 3


if __name__ == "__main__":
    raise SystemExit(main())
