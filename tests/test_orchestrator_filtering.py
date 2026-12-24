"""Direct checks on the filtering helpers split out of `orchestrator.py`.

Before the split these lived inside `Orchestrator` and were reached only through
`Orchestrator.filter_items()` in `tests/test_balanced_digest.py`. That still
passes if a helper is wrong in a way the orchestration happens to hide, so the
point here is to pin the helpers' own contracts: the deduplication key, the
score ordering that decides which duplicate survives, and the threshold rule.

`SimpleNamespace` stands in for `Config` where only one block is read, so a test
of the threshold rule does not have to spell out a whole configuration.
"""

from datetime import datetime, timezone
from itertools import count
from types import SimpleNamespace

from src.models import (
    ClassificationResult,
    ContentAnalysis,
    ContentItem,
    DigestConfig,
    ProcessingResult,
    SourceType,
)
from src.orchestrator_filtering import (
    _deduplication_item_key,
    _deduplication_url_key,
    apply_balanced_digest,
    item_score,
    merge_cross_source_duplicates,
    passes_profile_filter,
)

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
_IDSEED = count(1)


def make(url: str = "https://example.com/a", **overrides) -> ContentItem:
    base = {
        "id": f"item-{next(_IDSEED)}",
        "title": "t",
        "url": url,
        "content": "body",
        "source_type": SourceType.RSS,
        "published_at": NOW,
    }
    base.update(overrides)
    return ContentItem(**base)


def scored(item: ContentItem, score: float, profile: str = "tech-news") -> ContentItem:
    item.processing = ProcessingResult(
        classification=ClassificationResult(profile=profile, method="source_override"),
        analysis=ContentAnalysis(score=score, reason="test", summary="s"),
    )
    return item


def config_with(profile_settings: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        processing=SimpleNamespace(profile_settings=profile_settings or {}),
        digest=DigestConfig(),
    )


# ------------------------------------------------------------------ dedup key
def test_tracking_parameters_do_not_split_one_article() -> None:
    a = _deduplication_url_key("https://Example.com/x/?utm_source=t&utm_medium=m")
    b = _deduplication_url_key("https://example.com/x/")
    assert a == b


def test_a_meaningful_query_parameter_does_split_two_articles() -> None:
    """The normaliser must not be so eager that different pages collapse."""
    a = _deduplication_url_key("https://example.com/view?id=1")
    b = _deduplication_url_key("https://example.com/view?id=2")
    assert a != b


def test_default_ports_collapse_but_a_real_one_does_not() -> None:
    assert _deduplication_url_key("https://example.com:443/x") == _deduplication_url_key(
        "https://example.com/x"
    )
    assert _deduplication_url_key("https://example.com:8443/x") != _deduplication_url_key(
        "https://example.com/x"
    )


def test_an_app_only_locator_is_compared_verbatim() -> None:
    """No host, no query to normalise: a note id must not be URL-shaped."""
    a = _deduplication_item_key(make(url=None, locator="xhs-note-42"))
    b = _deduplication_item_key(make(url=None, locator="xhs-note-43"))
    assert a != b
    assert a[0] == "locator", "a bare id must not share the URL key's shape"


# ---------------------------------------------------------------- score order
def test_an_unscored_item_sorts_last_not_first() -> None:
    """-1 is deliberate: an unscored item must never outrank a scored one."""
    assert item_score(make()) == -1
    zero = scored(make(url="https://example.com/z"), 0.0)
    assert item_score(zero) == 0.0
    assert sorted([make(), zero], key=item_score, reverse=True)[0] is zero


# ------------------------------------------------------------------ threshold
def test_threshold_override_beats_the_profile_setting() -> None:
    item = scored(make(), 0.5)
    config = config_with()
    # No profile setting and no override: anything that scored passes.
    assert passes_profile_filter(config, item) is True
    # An explicit override is the last word.
    assert passes_profile_filter(config, item, threshold=0.9) is False
    assert passes_profile_filter(config, item, threshold=0.5) is True


def test_the_profile_setting_applies_when_no_override_is_given() -> None:
    item = scored(make(), 0.5)
    config = config_with({"tech-news": SimpleNamespace(threshold=0.9)})
    assert passes_profile_filter(config, item) is False
    # ...and the caller can still win with an explicit threshold.
    assert passes_profile_filter(config, item, threshold=0.1) is True


def test_an_item_with_no_analysis_never_passes() -> None:
    assert passes_profile_filter(config_with(), make()) is False


# -------------------------------------------------------------------- merging
def test_merging_keeps_the_richest_body_as_primary_and_appends_the_rest() -> None:
    """Appending is the contract: a second source may say something new.

    The primary is the longest body, and the shorter one is kept after it under
    a `--- From <source> ---` banner rather than discarded.
    """
    short = make(source_type=SourceType.RSS, content="short")
    long = make(source_type=SourceType.HACKERNEWS, content="a much longer body")
    merged = merge_cross_source_duplicates([short, long])
    assert len(merged) == 1
    body = merged[0].content
    assert body.startswith("a much longer body")
    assert "--- From rss ---" in body and "short" in body
    assert set(merged[0].metadata["merged_sources"]) == {"rss", "hackernews"}


def test_two_different_urls_are_not_merged() -> None:
    merged = merge_cross_source_duplicates(
        [make(url="https://example.com/a"), make(url="https://example.com/b")]
    )
    assert len(merged) == 2


def test_the_same_url_under_different_profiles_stays_separate() -> None:
    """One article can be wanted by two digests; merging them loses a section."""
    a = make(profile="tech-news")
    b = make(profile="finance-news")
    assert len(merge_cross_source_duplicates([a, b])) == 2


# ------------------------------------------------------------- balanced digest
def test_no_configuration_means_no_filtering() -> None:
    items = [make(), make(url="https://example.com/b")]
    result = apply_balanced_digest(config_with(), items, log=False)
    assert result.enabled is False
    assert result.items == items, "an unconfigured digest must not drop anything"
