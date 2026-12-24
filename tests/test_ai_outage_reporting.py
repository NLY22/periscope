"""A total AI failure must not be reported as a successful run.

Measured on a real run with a rejected DeepSeek key: 41 of 41 items failed with
`AuthenticationError`, the pipeline scored nothing and selected nothing, and it
still printed "Analyzed 41 items with AI" and "completed successfully" with exit
code 0. An operator reading that log has no reason to look any further.

The failure was absorbed one layer below the analyser: `ContentClassifier.resolve`
caught the auth error, fell back to the default profile with confidence 0, and
handed back a usable profile. So this pins both layers.

Per-item tolerance stays: one unparseable article must not abort a batch of
forty. The distinction is whether the cause is the item or the service.
"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import pytest

from src.ai.analyzer import AnalysisUnavailable, ContentAnalyzer, _is_fatal_ai_error
from src.ai.client import AIClient
from src.models import ContentItem, SourceType

REPO_ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)

CLASSIFICATION = '{"profile": "tech-news", "confidence": 0.9, "reason": "matches"}'
ANALYSIS = '{"score": 5.0, "reason": "ok", "summary": "s", "tags": []}'


class _ScriptedClient(AIClient):
    """Returns scripted outcomes in call order, then auth failure forever.

    The first version tried to tell the classifier and the analyser apart by
    scanning the prompt text; the prompts are profile-specific, so it returned a
    classification to the analysis call and the test passed for the wrong
    reason. Call order is the honest discriminator: `resolve` then `_analyze_item`
    per item.
    """

    def __init__(self, successes: int) -> None:
        self.calls = 0
        self.successes = successes

    async def complete(self, system: str, user: str, temperature=None, max_tokens=None) -> str:
        self.calls += 1
        if self.calls > self.successes:
            raise PermissionError("AuthenticationError: invalid api key")
        return CLASSIFICATION if self.calls % 2 == 1 else ANALYSIS


def _items(n: int) -> List[ContentItem]:
    return [
        ContentItem(
            id=f"it{i}",
            title=f"t{i}",
            url=f"https://example.com/{i}",
            content="body " * 40,
            source_type=SourceType.RSS,
            published_at=NOW,
        )
        for i in range(n)
    ]


def _analyzer(client: AIClient) -> ContentAnalyzer:
    """The real constructor, so the test exercises the production wiring."""
    from rich.console import Console

    from src.processing import ProfileRegistry

    return ContentAnalyzer(
        ai_client=client,
        profiles=ProfileRegistry.load(REPO_ROOT / "profiles", "tech-news"),
        console=Console(file=open(os.devnull, "w", encoding="utf-8")),
    )


def test_the_classifier_does_not_absorb_an_auth_failure() -> None:
    """The layer that hid the outage. Without this the rest cannot work."""
    from src.ai.classifier import ContentClassifier
    from src.processing import ProfileRegistry

    classifier = ContentClassifier(
        _ScriptedClient(successes=0),
        ProfileRegistry.load(REPO_ROOT / "profiles", "tech-news"),
    )
    with pytest.raises(PermissionError):
        asyncio.run(classifier.resolve(_items(1)[0]))


def test_every_item_failing_raises_instead_of_reporting_success() -> None:
    """A rejected key on the very first call, for every item."""
    analyzer = _analyzer(_ScriptedClient(successes=0))
    with pytest.raises(Exception) as excinfo:
        asyncio.run(analyzer.analyze_batch(_items(3)))
    message = str(excinfo.value)
    assert "AuthenticationError" in message or "api key" in message.lower(), message


def test_a_malformed_response_does_not_abort_the_batch() -> None:
    """The tolerance this change must not remove.

    A response the analyser cannot parse is a property of that one item, so the
    batch continues. Only auth/connectivity failures stop the run — the
    distinction is what keeps one bad article from killing forty.
    """
    from src.ai.analyzer import ContentAnalysis  # noqa: F401  (documented type)

    class _Garbled(_ScriptedClient):
        async def complete(self, system, user, temperature=None, max_tokens=None):
            self.calls += 1
            if self.calls % 2 == 0:
                return "not json at all"
            return CLASSIFICATION

    analyzer = _analyzer(_Garbled(successes=10**9))
    result = asyncio.run(analyzer.analyze_batch(_items(2)))

    assert len(result) == 2, "an unparseable response must not remove the item"
    # The analyser degrades an unparseable response to default scores rather than
    # raising (see the "using defaults" warning it logs), so the assertion is
    # that the batch completed — not that a failure flag was set.
    assert all(item.processing is not None for item in result)


def test_an_empty_batch_is_not_a_failure() -> None:
    analyzer = _analyzer(_ScriptedClient(successes=0))
    assert asyncio.run(analyzer.analyze_batch([])) == []


@pytest.mark.parametrize(
    "error, fatal",
    [
        (PermissionError("AuthenticationError: invalid api key"), True),
        (RuntimeError("401 Unauthorized"), True),
        (RuntimeError("Invalid API key provided"), True),
        (RuntimeError("database is locked"), False),
        (ValueError("field 'score' is not a number"), False),
    ],
)
def test_the_fatal_error_classifier_is_neither_too_narrow_nor_too_broad(error, fatal) -> None:
    """It has to catch an auth failure wrapped by tenacity, and nothing else."""
    assert _is_fatal_ai_error(error) is fatal


def test_a_wrapped_authentication_error_is_followed_through_the_cause() -> None:
    """tenacity's `RetryError` message is only a future repr; the cause is the point."""
    cause = PermissionError("AuthenticationError: invalid api key")
    wrapper = RuntimeError("RetryError[<Future ...>]")
    wrapper.__cause__ = cause
    assert _is_fatal_ai_error(wrapper) is True, (
        "the wrapper's own text says nothing; the cause must be inspected"
    )


def test_the_main_entry_point_recognises_the_exception() -> None:
    """Otherwise the run prints a traceback and buries the one useful line."""
    source = (REPO_ROOT / "src" / "main.py").read_text(encoding="utf-8")
    assert "AnalysisUnavailable" in source
