"""Deduplication, profile thresholding, and balanced digest selection helpers."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import unquote_plus, urlsplit

from .corpus.sections import marker_sections_to_model
from .models import Config, ContentItem


_TRACKING_QUERY_PARAMETERS = {
    "_ga",
    "dclid",
    "fbclid",
    "gclid",
    "igshid",
    "li_fat_id",
    "mc_cid",
    "mc_eid",
    "msclkid",
    "ttclid",
    "twclid",
    "vero_id",
}


def _deduplication_url_key(url: str) -> tuple[str, str, str, str, Optional[int], str, str]:
    """Return a conservative URL identity key for cross-source deduplication."""
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    if (scheme, port) in {("http", 80), ("https", 443)}:
        port = None

    path = parsed.path.rstrip("/") or "/"
    query_parts = []
    for part in parsed.query.split("&") if parsed.query else []:
        name = unquote_plus(part.partition("=")[0]).lower()
        if name.startswith("utm_") or name in _TRACKING_QUERY_PARAMETERS:
            continue
        query_parts.append(part)

    return (
        scheme,
        parsed.username or "",
        parsed.password or "",
        host,
        port,
        path,
        "&".join(query_parts),
    )


def _deduplication_item_key(item: ContentItem) -> tuple:
    """Identity key for cross-source deduplication."""
    locator = item.locator or (str(item.url) if item.url else "")
    if "://" in locator:
        return _deduplication_url_key(locator)
    return ("locator", locator)


def item_score(item: ContentItem) -> float:
    """Return numeric analysis score for sorting, or -1 when unscored."""
    if item.processing and item.processing.analysis and item.processing.analysis.score is not None:
        return item.processing.analysis.score
    return -1


@dataclass
class BalancedDigestResult:
    """Items and selection statistics from balanced digest filtering."""

    items: List[ContentItem]
    enabled: bool = False
    group_counts: Dict[str, int] = field(default_factory=dict)
    group_limits: Dict[str, Optional[int]] = field(default_factory=dict)
    duplicate_categories: List[str] = field(default_factory=list)


@dataclass
class FilteringPipelineResult:
    """Items and statistics from score, topic, and digest filtering."""

    items: List[ContentItem]
    threshold_count: int
    topic_dedup_count: int
    topic_dedup_removed: int
    balanced_digest: BalancedDigestResult
    eligible_count: Optional[int] = None


def merge_cross_source_duplicates(items: List[ContentItem]) -> List[ContentItem]:
    """Merge items that point to the same URL/locator within the same profile."""
    url_groups: Dict[tuple[object, ...], List[ContentItem]] = {}
    for item in items:
        if isinstance(item.profile, list):
            requested_profile: object = tuple(
                profile_id.strip() for profile_id in item.profile
            )
        else:
            requested_profile = (item.profile or "auto").strip() or "auto"
        key = (*_deduplication_item_key(item), requested_profile)
        url_groups.setdefault(key, []).append(item)

    merged = []
    for group in url_groups.values():
        group_copies = [item.model_copy(deep=True) for item in group]
        if len(group) == 1:
            merged.append(group_copies[0])
            continue

        primary = max(group_copies, key=lambda x: len(x.content or ""))
        all_sources = []
        for item in group_copies:
            if item.source_type.value not in all_sources:
                all_sources.append(item.source_type.value)
            for mk, mv in item.metadata.items():
                if mk not in primary.metadata or not primary.metadata[mk]:
                    primary.metadata[mk] = mv

            if item is not primary and item.content:
                if primary.sections or item.sections:
                    if not primary.sections:
                        primary.sections.extend(marker_sections_to_model(primary.content))
                    primary.sections.extend(
                        list(item.sections) or marker_sections_to_model(item.content)
                    )
                    primary.rebuild_content()
                elif primary.content and item.content not in primary.content:
                    primary.content = (primary.content or "") + (
                        f"\n\n--- From {item.source_type.value} ---\n" + item.content
                    )

        primary.metadata["merged_sources"] = all_sources
        merged.append(primary)

    return merged


def passes_profile_filter(
    config: Config,
    item: ContentItem,
    threshold: Optional[float] = None,
) -> bool:
    """Return True when the item passes its profile's score threshold."""
    if not item.processing or not item.processing.analysis:
        return False
    profile_id = item.processing.classification.profile
    settings = config.processing.profile_settings.get(profile_id)
    effective_threshold = threshold
    if effective_threshold is None and settings is not None:
        effective_threshold = settings.threshold
    if effective_threshold is None:
        return True
    score = item.processing.analysis.score
    return score is not None and score >= effective_threshold


def apply_balanced_digest(
    config: Config,
    items: List[ContentItem],
    *,
    console: Any = None,
    icons: Optional[Dict[str, str]] = None,
    log: bool = True,
) -> BalancedDigestResult:
    """Apply configured category quotas and the final item cap."""
    digest = config.digest
    groups = digest.category_groups
    max_items = digest.max_items

    if not groups and max_items is None:
        return BalancedDigestResult(items=items)

    sorted_items = sorted(items, key=item_score, reverse=True)

    category_to_group: Dict[str, str] = {}
    duplicate_categories: List[str] = []
    for group_key, group in groups.items():
        for category in group.categories:
            if category in category_to_group:
                if category_to_group[category] != group_key:
                    duplicate_categories.append(category)
                continue
            category_to_group[category] = group_key

    if log and console is not None:
        for category in sorted(set(duplicate_categories)):
            first_group = category_to_group[category]
            console.print(
                f"[yellow]Warning: category '{category}' is configured in multiple "
                f"groups; using '{first_group}'.[/yellow]"
            )

    selected: List[tuple[ContentItem, str]] = []
    group_counts: Dict[str, int] = defaultdict(int)
    default_group = digest.default_group

    for item in sorted_items:
        category = item.metadata.get("category")
        group_key = (
            category_to_group.get(category, default_group)
            if isinstance(category, str)
            else default_group
        )
        limit = groups[group_key].limit if group_key in groups else digest.default_group_limit
        if limit is not None and group_counts[group_key] >= limit:
            continue
        selected.append((item, group_key))
        group_counts[group_key] += 1

    if max_items is not None:
        selected = selected[:max_items]

    final_counts: Dict[str, int] = defaultdict(int)
    for _, group_key in selected:
        final_counts[group_key] += 1

    group_limits: Dict[str, Optional[int]] = {
        group_key: group.limit for group_key, group in groups.items()
    }
    group_limits.setdefault(default_group, digest.default_group_limit)

    if log and console is not None and icons is not None:
        console.print(
            f"{icons['balance']} Balanced digest selected "
            f"{len(selected)}/{len(items)} items"
        )
        for group_key, group in groups.items():
            label = group.name or group_key
            console.print(
                f"      {icons['detail']} {label}: "
                f"{final_counts.get(group_key, 0)}/{group.limit}"
            )
        if final_counts.get(default_group, 0) or digest.default_group_limit is not None:
            limit_label = (
                str(digest.default_group_limit)
                if digest.default_group_limit is not None
                else "unlimited"
            )
            console.print(
                f"      {icons['detail']} {default_group}: "
                f"{final_counts.get(default_group, 0)}/{limit_label}"
            )
        console.print("")

    return BalancedDigestResult(
        items=[item for item, _ in selected],
        enabled=True,
        group_counts=dict(final_counts),
        group_limits=group_limits,
        duplicate_categories=sorted(set(duplicate_categories)),
    )
