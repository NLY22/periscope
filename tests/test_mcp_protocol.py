"""The MCP server has to answer over its real stdio protocol, not just import.

`server.py` registering 36 tools proves the decorators ran. The README promises
something stronger — "通过标准 stdio 协议提供 36 个原生工具，供外部智能体驱动" —
and a subprocess handshake is the only thing that exercises it: framing, the
`initialize` negotiation, `tools/list`, and a `tools/call` round trip.

Everything invoked here is read-only and path-free, so the test needs no network,
no API key and no corpus.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


async def _talk(payload: dict, *, expect_id: int, timeout: float = 60) -> dict:
    """Run one complete request/response exchange against a fresh server process."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env.pop(key, None)
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "src.mcp.server",
        cwd=str(REPO_ROOT), env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        handshake = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
        }
        for message in (handshake, {"jsonrpc": "2.0", "method": "notifications/initialized"}, payload):
            process.stdin.write((json.dumps(message) + "\n").encode())
        await process.stdin.drain()

        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            assert remaining > 0, "the server never answered"
            line = await asyncio.wait_for(process.stdout.readline(), timeout=remaining)
            assert line, "the server closed the stream"
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue  # startup logging may precede the handshake
            if message.get("id") == expect_id:
                return message
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=15)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()


def _run(payload: dict, *, expect_id: int) -> dict:
    return asyncio.run(_talk(payload, expect_id=expect_id))


def test_the_server_completes_a_handshake_and_lists_its_tools() -> None:
    """`initialize` + `tools/list` over stdio, which is what an agent does first."""
    response = _run({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, expect_id=2)

    tools = response.get("result", {}).get("tools", [])
    assert len(tools) == 36, f"tools/list returned {len(tools)}"
    names = {tool["name"] for tool in tools}
    assert {"ps_corpus_stats", "ps_run_pipeline", "ps_investigation_list"} <= names
    # A tool an agent cannot describe is a tool it cannot call.
    assert all(tool.get("description") for tool in tools)
    assert all(tool.get("inputSchema") for tool in tools)


def test_a_read_only_tool_answers_through_the_protocol() -> None:
    """`tools/call` round trip: the reply has to be MCP-shaped, not a traceback."""
    response = _run(
        {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "ps_get_metrics", "arguments": {}},
        },
        expect_id=3,
    )

    result = response.get("result", {})
    assert result.get("isError") is False, result
    text = "".join(
        block.get("text", "") for block in result.get("content", [])
        if block.get("type") == "text"
    )
    assert text, "an empty reply is not an answer"
    payload = json.loads(text)
    assert payload.get("ok") is True
    assert payload.get("tool") == "ps_get_metrics"


def test_an_unknown_tool_is_reported_as_an_error_not_a_crash() -> None:
    """An agent that guesses a name must get a parseable refusal."""
    ghost = "ps_" + "notarealtool"
    response = _run(
        {
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": ghost, "arguments": {}},
        },
        expect_id=4,
    )

    assert "result" in response, f"expected a JSON-RPC result, got {response}"
    assert response["result"].get("isError") is True
