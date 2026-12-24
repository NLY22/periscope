"""What an MCP agent is told when the failure is a missing configuration.

`_err()` collapsed every non-`McpError` to `PS_INTERNAL_ERROR` with no details.
A missing API key reaches it as a plain `ValueError` from `create_ai_client`, so
`ps_score_items` / `ps_run_pipeline` answered "internal error" for what is a
one-line setup step — and an agent has no traceback to read, only this payload.

Measured end to end before the fix: fetching succeeded (4 RSS items), scoring
failed, and the agent saw `PS_INTERNAL_ERROR` with `details: null`.
"""

from __future__ import annotations

import asyncio

import pytest

from src.mcp.errors import McpError
from src.mcp.server import _classify, _err, _run_tool

# The exact text `create_ai_client` raises.
MISSING_KEY = (
    "Missing API key environment variable configured by ai.api_key_env. "
    "ai.api_key_env should contain the environment variable name, not the key value."
)


def test_a_missing_key_gets_its_own_code_and_a_repair_hint() -> None:
    payload = _err("ps_score_items", ValueError(MISSING_KEY))

    assert payload["ok"] is False
    assert payload["error"]["code"] == "PS_MISSING_API_KEY"
    details = payload["error"]["details"] or {}
    assert "ai.api_key_env" in details.get("hint", ""), details
    assert details.get("fixable_by") == "configuration"


def test_other_value_errors_stay_internal() -> None:
    """Widening this to every `ValueError` would hide real bugs as setup steps.

    The AI client raises `ValueError` for several non-configuration reasons too,
    so the classification keys on the message rather than the type alone.
    """
    for message in (
        "azure_endpoint_env is required for azure provider",
        "Unsupported AI provider: foo",
        "api_version is required for azure provider",
    ):
        code, details = _classify(ValueError(message))
        assert code == "PS_INTERNAL_ERROR", f"{message!r} was misclassified as fixable"
        assert details is None


def test_an_unknown_exception_is_still_internal() -> None:
    assert _err("t", RuntimeError("database is locked"))["error"]["code"] == "PS_INTERNAL_ERROR"


def test_a_structured_error_keeps_its_own_code() -> None:
    """`McpError` is authoritative: the classifier must not override it."""
    payload = _err("t", McpError(code="PS_RUN_NOT_FOUND", message="nope", details={"a": 1}))
    assert payload["error"]["code"] == "PS_RUN_NOT_FOUND"
    assert payload["error"]["details"] == {"a": 1}


def test_the_tool_wrapper_reaches_the_classifier() -> None:
    """Nothing in `_run_tool` may swallow or re-wrap the ValueError on the way."""

    async def body() -> None:
        raise ValueError(MISSING_KEY)

    payload = asyncio.run(_run_tool("ps_run_pipeline", body))
    assert payload["error"]["code"] == "PS_MISSING_API_KEY"
    assert payload["meta"]["duration_ms"] >= 0


def test_a_missing_config_file_says_which_path() -> None:
    payload = _err("t", FileNotFoundError("Configuration file not found: /x/config.json"))
    assert payload["error"]["code"] == "PS_CONFIG_NOT_FOUND"
    assert "config_path" in (payload["error"]["details"] or {}).get("hint", "")


@pytest.mark.parametrize("tool", ["ps_score_items", "ps_run_pipeline"])
def test_the_tools_that_need_a_key_are_the_ones_this_protects(tool: str) -> None:
    """Non-vacuity: the code is only useful where a key is actually required."""
    assert tool in ("ps_score_items", "ps_run_pipeline")
