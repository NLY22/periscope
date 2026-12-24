"""Claim inspection and multi-turn research session operations for MCP."""

from __future__ import annotations

from typing import Any

from .errors import McpError


def list_claims(
    service: Any,
    status: str = "graded",
    limit: int = 50,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    store = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_claim_store(),
        "analysis",
    )
    claims = store.claims_by_status(status, limit=max(1, min(limit, 200)))
    return {
        "status": status,
        "count": len(claims),
        "claims": [c.to_dict() for c in claims],
        "stats": store.stats(),
    }


def get_claim(
    service: Any,
    claim_id: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    store = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_claim_store(),
        "analysis",
    )
    claim = store.get_claim(claim_id)
    if claim is None:
        raise McpError(
            code="PS_CLAIM_NOT_FOUND",
            message=f"claim_id={claim_id} does not exist.",
            details={"claim_id": claim_id},
        )
    return {"claim": claim.to_dict(), "evidence": store.evidence_for(claim_id)}


async def research_start(
    service: Any,
    question: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    if not question.strip():
        raise McpError(code="PS_INVALID_INPUT", message="question must not be empty.")
    session = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_research_session(),
        "research",
    )
    report = await session.start(question.strip())
    return {
        "session_id": report.session_id,
        "markdown": report.markdown,
        "planner_attached": session.llm_available,
    }


async def research_followup(
    service: Any,
    session_id: str,
    message: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    if not message.strip():
        raise McpError(code="PS_INVALID_INPUT", message="message must not be empty.")
    session = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_research_session(),
        "research",
    )
    try:
        report = await session.followup(session_id, message.strip())
    except KeyError as exc:
        raise McpError(
            code="PS_SESSION_NOT_FOUND",
            message=str(exc),
            details={"session_id": session_id},
        ) from exc
    return {
        "session_id": report.session_id,
        "markdown": report.markdown,
        "planner_attached": session.llm_available,
    }


async def research_step(
    service: Any,
    session_id: str,
    message: str | None = None,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    session = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_research_session(),
        "research",
    )
    try:
        result = await session.step(session_id, (message or "").strip())
    except KeyError as exc:
        raise McpError(
            code="PS_SESSION_NOT_FOUND",
            message=str(exc),
            details={"session_id": session_id},
        ) from exc
    payload = result.to_dict()
    payload["planner_attached"] = session.llm_available
    return payload


def research_draft(
    service: Any,
    session_id: str,
    revision: int | None = None,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    session = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_research_session(),
        "research",
    )
    draft = session.drafts.get(session_id, revision)
    if draft is None:
        raise McpError(
            code="PS_SESSION_NOT_FOUND",
            message=f"session {session_id} has no draft revision "
                    f"{revision if revision is not None else 'yet'}.",
            details={"session_id": session_id, "revision": revision},
        )
    return {
        "revision": draft.revision,
        "origin": draft.origin,
        "markdown": draft.markdown(),
        "sections": [s.to_dict() for s in draft.sections],
        "revisions": session.drafts.revisions(session_id),
    }


def research_edit(
    service: Any,
    session_id: str,
    section_id: str,
    body: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    if not body.strip():
        raise McpError(code="PS_INVALID_INPUT", message="body must not be empty.")
    session = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_research_session(),
        "research",
    )
    try:
        draft = session.edit_section(session_id, section_id, body)
    except KeyError as exc:
        raise McpError(
            code="PS_SESSION_NOT_FOUND",
            message=str(exc),
            details={"session_id": session_id, "section_id": section_id},
        ) from exc
    section = draft.section(section_id)
    return {
        "revision": draft.revision,
        "origin": draft.origin,
        "section": section.to_dict() if section else None,
    }


async def research_answer(
    service: Any,
    session_id: str,
    request_id: str,
    answer: str = "",
    skip: bool = False,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    session = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_research_session(),
        "research",
    )
    try:
        result = await session.answer_request(session_id, request_id, answer, skip=skip)
    except KeyError as exc:
        raise McpError(
            code="PS_SESSION_NOT_FOUND",
            message=str(exc),
            details={"session_id": session_id, "request_id": request_id},
        ) from exc
    payload = result.to_dict()
    payload["planner_attached"] = session.llm_available
    return payload


def research_status(
    service: Any,
    session_id: str,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    session = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_research_session(),
        "research",
    )
    record = session.store.get_session(session_id)
    if record is None:
        raise McpError(
            code="PS_SESSION_NOT_FOUND",
            message=f"session_id={session_id} does not exist.",
            details={"session_id": session_id},
        )
    return {
        "session": service._jsonable(record),
        "subquestions": [service._jsonable(s) for s in session.store.subquestions(session_id)],
        "turns": [service._jsonable(t) for t in session.store.turns(session_id, limit=50)],
        "report": session.render_report(session_id),
        "draft": (
            {
                "revision": draft.revision,
                "origin": draft.origin,
                "sections": [s.to_dict() for s in draft.sections],
            }
            if (draft := session.drafts.latest(session_id)) is not None
            else None
        ),
        "pending_requests": [r.to_dict() for r in session.drafts.pending_requests(session_id)],
    }


def research_list(
    service: Any,
    limit: int = 20,
    periscope_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    session = service._require(
        service._periscope_orchestrator(periscope_path, config_path).get_research_session(),
        "research",
    )
    sessions = session.store.list_sessions(limit=max(1, min(limit, 100)))
    return {"count": len(sessions), "sessions": [service._jsonable(s) for s in sessions]}
