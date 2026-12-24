"""Shared application service for submitting bounded investigation rounds."""

from __future__ import annotations

from collections.abc import Callable
from typing import Sequence

from periscope.collection.crawling.engine import CrawlOptions
from periscope.investigations.crawl import stream_auto_search, stream_crawl
from periscope.investigations.pending import stream_pending_candidates
from periscope.investigations.planning import _is_followup
from periscope.investigations.runner import InvestigationRunner


def submit_investigation_round(
    runner: InvestigationRunner,
    investigation_id: str,
    *,
    message: str,
    request_key: str,
    seeds: Sequence[str] = (),
    seeds_provided: bool = True,
    budget: float = 120,
    max_pages: int | None = None,
    depth: int = 2,
    crawl_fn: Callable = stream_crawl,
    auto_search_fn: Callable = stream_auto_search,
    resume_fn: Callable = stream_pending_candidates,
) -> str:
    """Validate options, inherit followup scope, and submit one investigation round."""
    resolved_seeds = list(seeds)
    if not seeds_provided and _is_followup(message):
        resolved_seeds = runner.store.previous_options(investigation_id, request_key).get("seeds") or []
    if (
        len(resolved_seeds) > 6
        or (max_pages is not None and not 1 <= max_pages <= 50)
        or not 0 <= depth <= 5
        or not 30 <= budget <= 180
    ):
        raise ValueError("invalid seeds or collection limits")

    options = (
        CrawlOptions(
            tuple(resolved_seeds),
            max_pages=max_pages if max_pages is not None else 12,
            depth=depth,
            budget=budget,
            include_seed=True,
        )
        if resolved_seeds
        else None
    )
    collector = (
        (lambda msg: crawl_fn(msg, options))
        if options
        else (lambda msg: auto_search_fn(msg, budget=budget, max_pages=max_pages, depth=depth, emit_progress=True))
    )
    plan_collector = (
        None
        if options or max_pages is not None
        else (lambda query, variants: auto_search_fn(query, budget=budget, depth=depth, variants=variants, emit_progress=True))
    )
    return runner.submit(
        investigation_id,
        message,
        request_key,
        collector=collector,
        budget=budget,
        options={
            "seeds": resolved_seeds,
            "budget": budget,
            "max_pages": max_pages,
            "depth": depth,
        },
        plan_collector=plan_collector,
        resume_collector=resume_fn,
    )
