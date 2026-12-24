"""Periscope package."""

from ._envproxy import sanitize_no_proxy as _sanitize_no_proxy

# Repair a NO_PROXY list httpx cannot parse before this package's clients are
# built; see `_envproxy` for why a bare `::1` entry is fatal at construction.
_sanitize_no_proxy()
