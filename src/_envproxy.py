"""Make ``NO_PROXY`` survivable for httpx.

httpx 0.28 reads ``NO_PROXY`` when a client is *constructed* and turns each
entry into a URL pattern. Bare IPv6 literals are handled by a dedicated branch
(``is_ipv6_hostname`` -> ``all://[::1]``), but the bracketed spelling is not
recognised there, falls through to the generic branch, and becomes
``all://*[::1]`` -- which the URL parser rejects with
``InvalidURL: Invalid port: ':1]'`` before a single byte is sent.

That is not a corner case: proxy managers on Windows commonly emit
``NO_PROXY=...,localhost,::1,[::1]``, and then *every* client in the process
fails, which reads as "the project is broken" rather than "your proxy manager
wrote one entry httpx cannot parse".

So the repair is to **unbracket** IPv6 literals and keep the bypass working:
``[::1]`` -> ``::1``, which httpx handles natively. Only an entry that is still
unparseable after that is dropped, because nothing is left to honour.

Called from ``src/__init__.py`` and ``periscope/__init__.py`` so it runs before
any client is built, whichever package the caller imported first. Idempotent
and silent: when the environment is already usable it changes nothing.
"""

from __future__ import annotations

import os
import re

#: Both spellings are read by httpx (`get_environment_proxies` checks both).
_PROXY_BYPASS_VARS = ("NO_PROXY", "no_proxy")

_BRACKETED_IPV6 = re.compile(r"^\[([0-9A-Fa-f:.]+)\]$")
# A bare literal httpx treats as a pattern *and* fails to parse: two or more
# colons with no brackets. Single-colon entries (`host:port`) are legal.
_BARE_IPV6 = re.compile(r"^[0-9A-Fa-f:.]+:[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*$")


def _parses(entry: str) -> bool:
    """Would httpx accept this ``NO_PROXY`` entry?

    Mirrors what httpx actually builds rather than guessing: its IPv6 branch
    wraps a bare literal itself (`all://[::1]`), so checking `all://::1` would
    reject the one spelling httpx handles correctly.
    """
    try:
        from httpx import URL
        from httpx._utils import is_ipv6_hostname

        URL(f"all://[{entry}]" if is_ipv6_hostname(entry) else f"all://{entry}")
    except Exception:  # noqa: BLE001 - any rejection means httpx would crash
        return False
    return True


def _normalise(entry: str) -> str | None:
    """Repair one entry. ``None`` means nothing usable is left."""
    # `[::1]`: httpx's IPv6 branch wants the bare form and builds the brackets.
    bracketed = _BRACKETED_IPV6.match(entry)
    if bracketed:
        entry = bracketed.group(1)
    if _parses(entry):
        return entry
    if _BARE_IPV6.match(entry):
        # Looks like an address still, so the failure is not a shape httpx can
        # take; there is no honest bypass value to substitute.
        return None
    if "://" in entry and _parses(entry):
        return entry
    return None


def sanitize_no_proxy() -> list[str]:
    """Repair ``NO_PROXY`` in place. Returns the entries that had to be dropped.

    An empty return list means the environment was already usable. The list is
    for callers that want to log it; nothing in the project needs to act on it.
    """
    present = [name for name in _PROXY_BYPASS_VARS if os.environ.get(name)]
    if not present:
        return []

    # Both spellings can be set with different values, and which one httpx sees
    # depends on lookup order, so merge and then write both back identically --
    # leaving a stale duplicate behind would restore the broken entry.
    entries: list[str] = []
    for name in present:
        for part in os.environ[name].split(","):
            part = part.strip()
            if part and part not in entries:
                entries.append(part)

    repaired: list[str] = []
    dropped: list[str] = []
    for entry in entries:
        fixed = _normalise(entry)
        if fixed is None:
            dropped.append(entry)
        elif fixed not in repaired:
            repaired.append(fixed)

    joined = ",".join(repaired)
    for name in present:
        if os.environ[name] != joined:
            os.environ[name] = joined
    return dropped
