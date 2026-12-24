"""Investigation backend client, evidence lookup, and public crawl helpers for MCP."""

from __future__ import annotations

import math
import os
from typing import Any
from urllib.parse import quote, urlsplit

from .errors import McpError


async def call_investigation_backend(
    method: str,
    path: str,
    *,
    payload: dict | None = None,
    params: dict | None = None,
) -> dict[str, Any]:
    """Forward investigation calls to the local Periscope web backend."""
    import httpx

    base = os.environ.get("PERISCOPE_BACKEND_URL", "http://127.0.0.1:8790").rstrip("/")
    try:
        parsed = urlsplit(base)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
            or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        ):
            raise ValueError("backend must be a local HTTP origin")
    except ValueError as exc:
        raise McpError(code="PS_INVALID_INPUT", message=str(exc)) from exc
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False, trust_env=False) as client:
            response = await client.request(method, base + path, json=payload, params=params)
    except httpx.RequestError as exc:
        raise McpError(
            code="PS_BACKEND_UNAVAILABLE",
            message="Start the local Periscope web backend first.",
        ) from exc
    if response.status_code >= 400 or response.is_redirect:
        code = (
            "PS_INVALID_INPUT"
            if response.status_code in {400, 422}
            else "PS_NOT_FOUND"
            if response.status_code == 404
            else "PS_BACKEND_ERROR"
        )
        message = f"Local backend returned HTTP {response.status_code}."
        if response.status_code in {400, 404}:
            try:
                detail = response.json().get("detail")
                if isinstance(detail, str):
                    message = detail[:300]
            except (ValueError, AttributeError):
                pass
        raise McpError(code=code, message=message)
    return response.json()


def get_evidence_snapshot(service: Any, *, object_id: str, version_id: str,
                          periscope_path: str | None = None, config_path: str | None = None) -> dict[str, Any]:
    """Read one versioned evidence snapshot directly from the local corpus."""
    corpus = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_corpus(),
        "corpus",
    )
    if not corpus._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='evidence_versions'").fetchone():
        raise McpError(code="PS_NOT_FOUND", message="evidence version not found")
    from periscope.evidence.versions import EvidenceVersions

    store = EvidenceVersions(corpus)
    version = store.get_version(object_id, version_id)
    if version is None:
        raise McpError(code="PS_NOT_FOUND", message="evidence version not found")
    return {
        "object_id": object_id,
        "version_id": version_id,
        "version": version,
        "observations": store.observations(object_id, version_id),
        "observations_limit": 50,
    }


async def run_public_crawl(
    service: Any,
    *,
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
    """Run the shared bounded crawler and optionally persist batches via journal."""
    from periscope.collection.crawling.engine import CrawlOptions, crawl_async

    try:
        if not topic.strip() or not 1 <= len(seeds) <= 6:
            raise ValueError("a topic and one to six seed URLs are required")
        if not 1 <= max_pages <= 50 or not 0 <= depth <= 5:
            raise ValueError("max_pages must be 1–50 and depth must be 0–5")
        if not math.isfinite(budget) or not 0 < budget <= 180:
            raise ValueError("budget must be greater than zero and at most 180 seconds")
        options = CrawlOptions(
            tuple(seeds),
            max_pages=max_pages,
            depth=depth,
            budget=budget,
            form_fields=tuple((form_fields or {}).items()),
        )
    except ValueError as exc:
        raise McpError(code="PS_INVALID_INPUT", message=str(exc)) from exc

    rows, stats = await crawl_async(topic.strip(), options)
    storage: dict[str, Any] = {"status": "not_requested"}
    if save:
        try:
            from periscope.evidence.journal import save_batch

            corpus = service._require(
                service._periscope_orchestrator(periscope_path, config_path).get_corpus(),
                "corpus",
            )
            storage = {"status": "saved", **save_batch(corpus, rows)}
        except Exception as exc:
            storage = {
                "status": "failed",
                "error": exc.code if isinstance(exc, McpError) else type(exc).__name__,
            }
    return {
        "topic": topic.strip(),
        "rows": rows,
        "reports": stats["reports"],
        "stats": {key: value for key, value in stats.items() if key != "reports"},
        "stored": storage["status"] == "saved",
        "storage": storage,
    }


def investigation_path(investigation_id: str, suffix: str = "") -> str:
    return "/api/investigations/" + quote(investigation_id, safe="") + suffix


def round_path(round_id: str, suffix: str = "") -> str:
    return "/api/investigation-rounds/" + quote(round_id, safe="") + suffix


def evidence_path(object_id: str) -> str:
    return "/api/evidence/" + quote(object_id, safe="")
