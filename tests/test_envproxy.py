"""Guard: a broken `NO_PROXY` must not stop the project from starting.

The bug this pins: httpx 0.28 parses `NO_PROXY` into URL patterns when a client
is *constructed*. Its IPv6 branch expects the bare spelling; the bracketed
`[::1]` that proxy managers on Windows commonly emit falls through to the
generic branch, becomes `all://*[::1]`, and the URL parser rejects it. So
`AsyncClient()` raised `InvalidURL: Invalid port: ':1]'` and 73 tests failed on
a machine whose proxy manager wrote exactly that entry -- with a message that
said nothing about `NO_PROXY`, and nothing wrong with the project.
"""

import asyncio
import os

import pytest

from src._envproxy import sanitize_no_proxy

_NAMES = ("NO_PROXY", "no_proxy")


@pytest.fixture(autouse=True)
def _restore_proxy_env():
    """Put the real environment back: this module rewrites process state."""
    saved = {name: os.environ.get(name) for name in _NAMES}
    yield
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _set_no_proxy(value: str) -> None:
    for name in _NAMES:
        os.environ[name] = value


def test_the_reported_broken_list_becomes_usable():
    """The exact entry list from the bug report: one client, no exception."""
    httpx = pytest.importorskip("httpx")
    _set_no_proxy(".corp.example,127.0.0.1,localhost,::1,[::1]")
    assert sanitize_no_proxy() == []

    client = httpx.AsyncClient(timeout=1)
    try:
        patterns = [str(mount.pattern) for mount in client._mounts]
        # The bypass entries that survive must still be in effect, or the repair
        # traded a crash for silently proxying loopback traffic.
        assert "all://localhost" in patterns
        assert "all://[::1]" in patterns
    finally:
        asyncio.run(client.aclose())


def test_a_bracketed_literal_is_unbracketed_not_dropped():
    """`[::1]` -> `::1`: httpx's own IPv6 branch adds the brackets back."""
    _set_no_proxy("localhost,[::1]")
    assert sanitize_no_proxy() == []
    assert os.environ["NO_PROXY"] == "localhost,::1"
    assert os.environ["no_proxy"] == "localhost,::1"


def test_a_healthy_environment_is_left_byte_for_byte():
    _set_no_proxy("127.0.0.1,localhost")
    assert sanitize_no_proxy() == []
    assert os.environ["NO_PROXY"] == "127.0.0.1,localhost"


def test_the_repair_is_idempotent():
    _set_no_proxy("localhost,[::1]")
    sanitize_no_proxy()
    first = os.environ["NO_PROXY"]
    sanitize_no_proxy()
    assert os.environ["NO_PROXY"] == first


@pytest.mark.skipif(
    os.name == "nt",
    reason="os.environ is case-insensitive on Windows, so two spellings cannot disagree there",
)
def test_both_spellings_end_up_identical():
    """A stale duplicate would undo the repair on the next lookup that sees it."""
    os.environ["NO_PROXY"] = "localhost,[::1]"
    os.environ["no_proxy"] = "localhost"
    sanitize_no_proxy()
    assert os.environ["NO_PROXY"] == os.environ["no_proxy"] == "localhost,::1"


def test_an_unrepairable_entry_is_dropped_and_reported():
    """`:::` cannot be a bypass value; say so instead of pretending it works."""
    _set_no_proxy("localhost,:::,[::1]")
    dropped = sanitize_no_proxy()
    assert dropped == [":::"]
    assert os.environ["NO_PROXY"] == "localhost,::1"


def test_no_no_proxy_at_all_is_a_no_op():
    for name in _NAMES:
        os.environ.pop(name, None)
    assert sanitize_no_proxy() == []
    assert not any(name in os.environ for name in _NAMES)
