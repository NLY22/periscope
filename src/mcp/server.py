"""MCP server entrypoint for Periscope."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Awaitable, Callable

from mcp.server.fastmcp import FastMCP
from rich.console import Console

from .._cli import add_log_level_argument
from ..logging_config import configure_logging
from .errors import McpError
from .service import PipelineService


console = Console(stderr=True)
mcp = FastMCP(name="periscope-mcp")
service = PipelineService(console=console)

SERVER_STARTED_AT = datetime.now(timezone.utc).isoformat()
METRICS: dict[str, Any] = {
    "started_at": SERVER_STARTED_AT,
    "tool_calls_total": 0,
    "tool_calls_success": 0,
    "tool_calls_failed": 0,
    "tool_calls_by_name": {},
    "tool_errors_by_code": {},
    "tool_last_duration_ms": {},
    "last_error": None,
}


def _ok(tool: str, data: dict[str, Any], duration_ms: float | None = None) -> dict[str, Any]:
    payload = {
        "ok": True,
        "tool": tool,
        "data": data,
        "meta": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    }
    if duration_ms is not None:
        payload["meta"]["duration_ms"] = round(duration_ms, 2)
    return payload


def _classify(error: Exception) -> tuple[str, Any]:
    """Give a fixable configuration failure its own code instead of "internal".

    Everything that is not an `McpError` used to become `PS_INTERNAL_ERROR`,
    which tells an agent "the server is broken" when the truth is often "set
    one environment variable". Measured: a missing API key reaches this function
    as a plain `ValueError` from `create_ai_client`, so `ps_score_items` and
    `ps_run_pipeline` reported an internal error with no hint at all, while the
    same failure raised as an `McpError` carried a code and a repair hint.

    Matching on the message is deliberate and narrow: `ValueError` is raised for
    a dozen different reasons in the AI client (`azure_endpoint_env is
    required`, `Unsupported AI provider`), and widening this to every
    `ValueError` would relabel real bugs as setup steps.
    """
    text = str(error)
    if isinstance(error, ValueError) and "api_key" in text.lower():
        return "PS_MISSING_API_KEY", {
            "hint": (
                "Export the environment variable named by `ai.api_key_env` "
                "(or put it in .env) and call the tool again."
            ),
            "fixable_by": "configuration",
        }
    if isinstance(error, FileNotFoundError):
        return "PS_CONFIG_NOT_FOUND", {"hint": "Check `periscope_path` / `config_path`."}
    return "PS_INTERNAL_ERROR", None


def _err(tool: str, error: Exception, duration_ms: float | None = None) -> dict[str, Any]:
    if isinstance(error, McpError):
        code = error.code
        message = error.message
        details = error.details
    else:
        code, details = _classify(error)
        message = str(error)

    payload = {
        "ok": False,
        "tool": tool,
        "error": {
            "code": code,
            "message": message,
            "details": details,
        },
        "meta": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    }
    if duration_ms is not None:
        payload["meta"]["duration_ms"] = round(duration_ms, 2)
    return payload


def _record_metrics(tool: str, ok: bool, duration_ms: float, error_code: str | None = None) -> None:
    METRICS["tool_calls_total"] += 1
    if ok:
        METRICS["tool_calls_success"] += 1
    else:
        METRICS["tool_calls_failed"] += 1

    by_name = METRICS["tool_calls_by_name"]
    by_name[tool] = by_name.get(tool, 0) + 1

    METRICS["tool_last_duration_ms"][tool] = round(duration_ms, 2)

    if error_code:
        by_code = METRICS["tool_errors_by_code"]
        by_code[error_code] = by_code.get(error_code, 0) + 1
        METRICS["last_error"] = {
            "tool": tool,
            "code": error_code,
            "at": datetime.now(timezone.utc).isoformat(),
        }


async def _run_tool(tool: str, runner: Callable[[], Any]) -> dict[str, Any]:
    """Run a tool body (sync or coroutine) with metrics + envelope framing."""
    started = perf_counter()
    try:
        result = runner()
        data = await result if isinstance(result, Awaitable) else result
        elapsed_ms = (perf_counter() - started) * 1000
        _record_metrics(tool, ok=True, duration_ms=elapsed_ms)
        return _ok(tool, data, duration_ms=elapsed_ms)
    except Exception as exc:
        elapsed_ms = (perf_counter() - started) * 1000
        payload = _err(tool, exc, duration_ms=elapsed_ms)
        code = payload["error"]["code"]
        _record_metrics(tool, ok=False, duration_ms=elapsed_ms, error_code=code)
        return payload


def _resource_result(resource: str, loader: Callable[[], Any]) -> dict[str, Any]:
    try:
        data = loader()
        return {
            "ok": True,
            "resource": resource,
            "data": data,
        }
    except Exception as exc:
        return _err(resource, exc)


def _metrics_snapshot() -> dict[str, Any]:
    uptime_seconds = (
        datetime.now(timezone.utc) - datetime.fromisoformat(METRICS["started_at"])
    ).total_seconds()
    return {
        **METRICS,
        "uptime_seconds": round(uptime_seconds, 2),
    }


@mcp.tool()
async def ps_validate_config(
    periscope_path: str | None = None,
    config_path: str | None = None,
    sources: list[str] | None = None,
    check_env: bool = True,
) -> dict[str, Any]:
    """Validate Periscope config and required environment variables."""

    return await _run_tool(
        "ps_validate_config",
        lambda: service.validate_config(
            periscope_path=periscope_path,
            config_path=config_path,
            sources=sources,
            check_env=check_env,
        ),
    )


@mcp.tool()
async def ps_fetch_items(
    hours: int = 24,
    run_id: str | None = None,
    periscope_path: str | None = None,
    config_path: str | None = None,
    sources: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch and deduplicate content into the raw stage."""

    return await _run_tool(
        "ps_fetch_items",
        lambda: service.fetch_items(
            hours=hours,
            run_id=run_id,
            periscope_path=periscope_path,
            config_path=config_path,
            sources=sources,
        ),
    )


@mcp.tool()
async def ps_score_items(
    run_id: str,
    source_stage: str = "raw",
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Score a stage into the scored stage."""

    return await _run_tool(
        "ps_score_items",
        lambda: service.score_items(
            run_id=run_id,
            source_stage=source_stage,
            periscope_path=periscope_path,
            config_path=config_path,
        ),
    )


@mcp.tool()
async def ps_filter_items(
    run_id: str,
    threshold: float | None = None,
    source_stage: str = "scored",
    topic_dedup: bool = True,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Filter scored items into the filtered stage."""

    return await _run_tool(
        "ps_filter_items",
        lambda: service.filter_items(
            run_id=run_id,
            threshold=threshold,
            source_stage=source_stage,
            topic_dedup=topic_dedup,
            periscope_path=periscope_path,
            config_path=config_path,
        ),
    )


@mcp.tool()
async def ps_enrich_items(
    run_id: str,
    source_stage: str = "filtered",
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Enrich filtered items into the enriched stage."""

    return await _run_tool(
        "ps_enrich_items",
        lambda: service.enrich_items(
            run_id=run_id,
            source_stage=source_stage,
            periscope_path=periscope_path,
            config_path=config_path,
        ),
    )


@mcp.tool()
async def ps_generate_summary(
    run_id: str,
    language: str = "zh",
    source_stage: str | None = None,
    periscope_path: str | None = None,
    config_path: str | None = None,
    save_to_periscope_data: bool = False,
) -> dict[str, Any]:
    """Generate a markdown summary from a stage."""

    return await _run_tool(
        "ps_generate_summary",
        lambda: service.generate_summary(
            run_id=run_id,
            language=language,
            source_stage=source_stage,
            periscope_path=periscope_path,
            config_path=config_path,
            save_to_periscope_data=save_to_periscope_data,
        ),
    )


@mcp.tool()
async def ps_run_pipeline(
    hours: int = 24,
    languages: list[str] | None = None,
    threshold: float | None = None,
    periscope_path: str | None = None,
    config_path: str | None = None,
    sources: list[str] | None = None,
    enrich: bool = True,
    topic_dedup: bool = True,
    save_to_periscope_data: bool = False,
) -> dict[str, Any]:
    """Run fetch -> score -> filter -> enrich -> summarize in one call."""

    return await _run_tool(
        "ps_run_pipeline",
        lambda: service.run_pipeline(
            hours=hours,
            languages=languages,
            threshold=threshold,
            periscope_path=periscope_path,
            config_path=config_path,
            sources=sources,
            enrich=enrich,
            topic_dedup=topic_dedup,
            save_to_periscope_data=save_to_periscope_data,
        ),
    )


@mcp.tool()
def ps_list_runs(limit: int = 20) -> dict[str, Any]:
    """List recent runs and stage states."""

    started = perf_counter()
    try:
        data = service.list_runs(limit=limit)
        elapsed_ms = (perf_counter() - started) * 1000
        _record_metrics("ps_list_runs", ok=True, duration_ms=elapsed_ms)
        return _ok("ps_list_runs", data, duration_ms=elapsed_ms)
    except Exception as exc:
        elapsed_ms = (perf_counter() - started) * 1000
        payload = _err("ps_list_runs", exc, duration_ms=elapsed_ms)
        _record_metrics(
            "ps_list_runs",
            ok=False,
            duration_ms=elapsed_ms,
            error_code=payload["error"]["code"],
        )
        return payload


@mcp.tool()
def ps_get_run_meta(run_id: str) -> dict[str, Any]:
    """Read run metadata."""

    started = perf_counter()
    try:
        data = service.get_run_meta(run_id)
        elapsed_ms = (perf_counter() - started) * 1000
        _record_metrics("ps_get_run_meta", ok=True, duration_ms=elapsed_ms)
        return _ok("ps_get_run_meta", data, duration_ms=elapsed_ms)
    except Exception as exc:
        elapsed_ms = (perf_counter() - started) * 1000
        payload = _err("ps_get_run_meta", exc, duration_ms=elapsed_ms)
        _record_metrics(
            "ps_get_run_meta",
            ok=False,
            duration_ms=elapsed_ms,
            error_code=payload["error"]["code"],
        )
        return payload


@mcp.tool()
def ps_get_run_stage(run_id: str, stage: str, max_items: int = 200) -> dict[str, Any]:
    """Read items from a run stage."""

    started = perf_counter()
    try:
        data = service.get_run_stage(run_id=run_id, stage=stage, max_items=max_items)
        elapsed_ms = (perf_counter() - started) * 1000
        _record_metrics("ps_get_run_stage", ok=True, duration_ms=elapsed_ms)
        return _ok("ps_get_run_stage", data, duration_ms=elapsed_ms)
    except Exception as exc:
        elapsed_ms = (perf_counter() - started) * 1000
        payload = _err("ps_get_run_stage", exc, duration_ms=elapsed_ms)
        _record_metrics(
            "ps_get_run_stage",
            ok=False,
            duration_ms=elapsed_ms,
            error_code=payload["error"]["code"],
        )
        return payload


@mcp.tool()
def ps_get_run_summary(run_id: str, language: str = "zh") -> dict[str, Any]:
    """Read a generated run summary."""

    started = perf_counter()
    try:
        data = service.get_run_summary(run_id=run_id, language=language)
        elapsed_ms = (perf_counter() - started) * 1000
        _record_metrics("ps_get_run_summary", ok=True, duration_ms=elapsed_ms)
        return _ok("ps_get_run_summary", data, duration_ms=elapsed_ms)
    except Exception as exc:
        elapsed_ms = (perf_counter() - started) * 1000
        payload = _err("ps_get_run_summary", exc, duration_ms=elapsed_ms)
        _record_metrics(
            "ps_get_run_summary",
            ok=False,
            duration_ms=elapsed_ms,
            error_code=payload["error"]["code"],
        )
        return payload


@mcp.tool()
def ps_get_metrics() -> dict[str, Any]:
    """Read in-memory server metrics."""

    started = perf_counter()
    try:
        data = _metrics_snapshot()
        elapsed_ms = (perf_counter() - started) * 1000
        _record_metrics("ps_get_metrics", ok=True, duration_ms=elapsed_ms)
        return _ok("ps_get_metrics", data, duration_ms=elapsed_ms)
    except Exception as exc:
        elapsed_ms = (perf_counter() - started) * 1000
        payload = _err("ps_get_metrics", exc, duration_ms=elapsed_ms)
        _record_metrics(
            "ps_get_metrics",
            ok=False,
            duration_ms=elapsed_ms,
            error_code=payload["error"]["code"],
        )
        return payload


# ------------------------------------------------------- periscope: evidence
@mcp.tool()
async def ps_investigation_create(question: str) -> dict[str, Any]:
    """Create an investigation in the running local web backend."""
    return await _run_tool("ps_investigation_create", lambda: service.investigation_create(question=question))


@mcp.tool()
async def ps_investigation_list(limit: int = 30) -> dict[str, Any]:
    """List investigations in the running local backend."""
    return await _run_tool("ps_investigation_list", lambda: service.investigation_list(limit=limit))


@mcp.tool()
async def ps_investigation_get(investigation_id: str) -> dict[str, Any]:
    """Read an investigation and its saved rounds."""
    return await _run_tool("ps_investigation_get", lambda: service.investigation_get(investigation_id=investigation_id))


@mcp.tool()
async def ps_investigation_submit(investigation_id: str, message: str, request_key: str,
                                  seeds: list[str] | None = None, budget: float = 120,
                                  max_pages: int | None = None, depth: int = 2) -> dict[str, Any]:
    """Submit a bounded round: use explicit URLs or discover configured public sources."""
    return await _run_tool("ps_investigation_submit", lambda: service.investigation_submit(
        investigation_id=investigation_id, message=message, request_key=request_key, seeds=seeds,
        budget=budget, max_pages=max_pages, depth=depth))


@mcp.tool()
async def ps_investigation_status(round_id: str, after: int = 0) -> dict[str, Any]:
    """Read a round's status and evidence events after a cursor."""
    return await _run_tool("ps_investigation_status", lambda: service.investigation_status(round_id=round_id, after=after))


@mcp.tool()
async def ps_investigation_stop(round_id: str) -> dict[str, Any]:
    """Stop a round in the running local backend."""
    return await _run_tool("ps_investigation_stop", lambda: service.investigation_stop(round_id=round_id))


@mcp.tool()
async def ps_investigation_evidence(object_id: str, version_id: str) -> dict[str, Any]:
    """Read the evidence version held by the running local backend."""
    return await _run_tool("ps_investigation_evidence", lambda: service.investigation_evidence(object_id=object_id, version_id=version_id))


@mcp.tool()
async def ps_evidence_get(
    object_id: str,
    version_id: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Read a saved public-web evidence snapshot by its fixed version."""
    return await _run_tool(
        "ps_evidence_get",
        lambda: service.evidence_get(object_id=object_id, version_id=version_id,
                                     periscope_path=periscope_path, config_path=config_path),
    )


@mcp.tool()
async def ps_crawl_public(
    topic: str,
    seeds: list[str],
    form_fields: dict[str, str] | None = None,
    max_pages: int = 12,
    depth: int = 2,
    budget: float = 30,
    save: bool = False,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Collect public pages and attachments from explicit URLs.

    Optional form_fields submit one public GET form. Use only non-sensitive
    values: query parameters and provenance are returned and may be stored.
    Set save to insert results into the configured evidence corpus.
    """
    return await _run_tool(
        "ps_crawl_public",
        lambda: service.crawl_public(topic=topic, seeds=seeds, form_fields=form_fields,
                                     max_pages=max_pages, depth=depth, budget=budget, save=save,
                                     periscope_path=periscope_path, config_path=config_path),
    )


@mcp.tool()
async def ps_corpus_stats(
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Evidence-corpus overview: stored items by source, clusters, runs, plus
    claim and research-session counters. The 'what do we already know' probe."""

    return await _run_tool(
        "ps_corpus_stats",
        lambda: service.corpus_stats(periscope_path=periscope_path, config_path=config_path)
    )


@mcp.tool()
async def ps_corpus_search(
    query: str,
    limit: int = 20,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Full-text search over every item ever collected (BM25, CJK-aware)."""

    return await _run_tool(
        "ps_corpus_search",
        lambda: service.corpus_search(query=query, limit=limit, periscope_path=periscope_path, config_path=config_path)
    )


@mcp.tool()
async def ps_corpus_recent(
    limit: int = 30,
    source_type: str | None = None,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Most recently published items in the corpus, optionally one source."""

    return await _run_tool(
        "ps_corpus_recent",
        lambda: service.corpus_recent(limit=limit, source_type=source_type, periscope_path=periscope_path, config_path=config_path)
    )


@mcp.tool()
async def ps_corpus_import(
    payload: dict[str, Any],
    tiering: str = "sections",
    dry_run: bool = False,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Import a user export ({"items": [...]}) into the evidence corpus.

    Each item declares its own authorship tiers through `sections`, so crowd
    text from an export cannot become evidence. Use this for sources Periscope
    must not scrape; see `src/mcp/README.md` for the payload shape.

    `dry_run=true` reports what would be accepted and which items are rejected,
    without storing anything.
    """

    return await _run_tool(
        "ps_corpus_import",
        lambda: service.corpus_import(payload=payload, tiering=tiering, dry_run=dry_run, periscope_path=periscope_path, config_path=config_path)
    )


@mcp.tool()
async def ps_list_claims(
    status: str = "graded",
    limit: int = 50,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Claims by pipeline status (extracted | linked | graded) with verdicts,
    confidence, trust, ungraded_reason and independent-source counts."""

    return await _run_tool(
        "ps_list_claims",
        lambda: service.list_claims(status=status, limit=limit, periscope_path=periscope_path, config_path=config_path)
    )


@mcp.tool()
async def ps_get_claim(
    claim_id: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """One claim in full: verdict, evidence rows, source independence."""

    return await _run_tool(
        "ps_get_claim",
        lambda: service.get_claim(claim_id=claim_id, periscope_path=periscope_path, config_path=config_path)
    )


@mcp.tool()
async def ps_research_start(
    question: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Open a long-session research task: decompose the question, investigate
    each sub-question against the corpus, return a cited markdown report.
    State persists — follow up later, even after restarts."""

    return await _run_tool(
        "ps_research_start",
        lambda: service.research_start(question=question, periscope_path=periscope_path, config_path=config_path),
    )


@mcp.tool()
async def ps_research_followup(
    session_id: str,
    message: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Push back on an existing session: the message can narrow, expand or
    challenge; the sub-question tree is revised and the report re-rendered."""

    return await _run_tool(
        "ps_research_followup",
        lambda: service.research_followup(session_id=session_id, message=message, periscope_path=periscope_path, config_path=config_path),
    )


@mcp.tool()
async def ps_research_step(
    session_id: str,
    message: str | None = None,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Advance a research session by ONE round and get back the delta.

    The loop chooses a verb each round: deepen a branch, fold the message into
    the question tree, finalise — or ask you for something only you can supply
    (then `pending_request` is non-null and the session parks). Returns the
    changed section ids and the new draft revision, not a whole re-rendered
    tree, so a round costs only what it touched.
    """

    return await _run_tool(
        "ps_research_step",
        lambda: service.research_step(session_id=session_id, message=message, periscope_path=periscope_path, config_path=config_path),
    )


@mcp.tool()
async def ps_research_draft(
    session_id: str,
    revision: int | None = None,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Read the research document as a versioned draft: revision, origin
    (render | user_edit | merge), and per-section state — locked, stale, and
    the evidence item ids behind each section. Omit `revision` for the latest."""

    return await _run_tool(
        "ps_research_draft",
        lambda: service.research_draft(session_id=session_id, revision=revision, periscope_path=periscope_path, config_path=config_path),
    )


@mcp.tool()
async def ps_research_edit(
    session_id: str,
    section_id: str,
    body: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Rewrite one section as the author. Stored as its own revision and locked,
    so a later recompute marks it stale instead of overwriting your prose."""

    return await _run_tool(
        "ps_research_edit",
        lambda: service.research_edit(session_id=session_id, section_id=section_id, body=body, periscope_path=periscope_path, config_path=config_path),
    )


@mcp.tool()
async def ps_research_answer(
    session_id: str,
    request_id: str,
    answer: str = "",
    skip: bool = False,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Reply to a question the session asked (`skip: true` to decline), then the
    loop continues. A parked session is not stuck: this is how you unpark it."""

    return await _run_tool(
        "ps_research_answer",
        lambda: service.research_answer(session_id=session_id, request_id=request_id, answer=answer, skip=skip, periscope_path=periscope_path, config_path=config_path),
    )


@mcp.tool()
async def ps_research_status(
    session_id: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Session state: sub-question tree with statuses/answers/evidence ids,
    turn history, and the current rendered report."""

    return await _run_tool(
        "ps_research_status",
        lambda: service.research_status(session_id=session_id, periscope_path=periscope_path, config_path=config_path)
    )


@mcp.tool()
async def ps_research_list(
    limit: int = 20,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Recent research sessions with their questions and statuses."""

    return await _run_tool(
        "ps_research_list",
        lambda: service.research_list(limit=limit, periscope_path=periscope_path, config_path=config_path)
    )


@mcp.tool()
async def ps_send_webhook(
    date: str,
    language: str = "zh",
    important_items: int = 0,
    all_items: int = 0,
    result: str = "success",
    summary: str = "",
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Send a webhook notification with the given variables.

    Uses the webhook URL (from environment variable), request_body template,
    and headers from the Periscope config. Template variables #{date}, #{language},
    #{important_items}, #{all_items}, #{result}, #{timestamp},
    #{summary} are replaced in the URL and request_body before sending.
    """

    return await _run_tool(
        "ps_send_webhook",
        lambda: service.send_webhook(
            date=date,
            language=language,
            important_items=important_items,
            all_items=all_items,
            result=result,
            summary=summary,
            periscope_path=periscope_path,
            config_path=config_path,
        ),
    )


@mcp.resource("periscope://server/info")
def r_server_info() -> dict[str, Any]:
    """Server metadata resource."""

    return {
        "name": "periscope-mcp",
        "started_at": SERVER_STARTED_AT,
        "runs_root": str(service.runs_root.resolve()),
    }


@mcp.resource("periscope://metrics")
def r_metrics() -> dict[str, Any]:
    """In-memory metrics snapshot."""

    return _resource_result("periscope://metrics", _metrics_snapshot)


@mcp.resource("periscope://runs")
def r_runs() -> dict[str, Any]:
    """Recent run list."""

    return _resource_result("periscope://runs", lambda: service.list_runs(limit=30))


@mcp.resource("periscope://runs/{run_id}/meta")
def r_run_meta(run_id: str) -> dict[str, Any]:
    """Run metadata resource."""

    return _resource_result(
        f"periscope://runs/{run_id}/meta",
        lambda: service.get_run_meta(run_id),
    )


@mcp.resource("periscope://runs/{run_id}/items/{stage}")
def r_run_items(run_id: str, stage: str) -> dict[str, Any]:
    """Run stage items resource."""

    return _resource_result(
        f"periscope://runs/{run_id}/items/{stage}",
        lambda: service.get_run_stage(run_id=run_id, stage=stage, max_items=200),
    )


@mcp.resource("periscope://runs/{run_id}/summary/{language}")
def r_run_summary(run_id: str, language: str) -> dict[str, Any]:
    """Run summary resource."""

    return _resource_result(
        f"periscope://runs/{run_id}/summary/{language}",
        lambda: service.get_run_summary(run_id=run_id, language=language),
    )


@mcp.resource("periscope://config/effective")
def r_effective_config() -> dict[str, Any]:
    """Effective default config resolved from local Periscope path."""

    return _resource_result("periscope://config/effective", service.get_effective_config)


def main() -> None:
    """Run MCP server over stdio."""
    parser = argparse.ArgumentParser(description="Periscope MCP server")
    add_log_level_argument(parser, default="INFO")
    args = parser.parse_args()

    configure_logging(console, level=args.log_level)

    mcp.run()


if __name__ == "__main__":
    main()
