"""periscope: focused Periscope components."""

from src._envproxy import sanitize_no_proxy as _sanitize_no_proxy

# Same repair as `src/__init__.py`: whichever package is imported first must
# clean the environment, or the other one's clients fail at construction.
_sanitize_no_proxy()
