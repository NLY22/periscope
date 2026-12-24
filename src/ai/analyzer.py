"""Content analysis using AI."""

import asyncio
import logging
from typing import List, Optional
from pydantic import ValidationError
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, MofNCompleteColumn
from tenacity import retry, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)

from .client import AIClient
from .classifier import ContentClassifier
from .prompting.analysis import analysis_system_prompt, analysis_user_prompt
from .utils import parse_json_response
from ..models import ContentAnalysis, ContentItem
from ..processing.content import select_content, split_item_content
from ..processing.profiles import ProfileRegistry

DEFAULT_THROTTLE_SEC = 0.0


def _is_fatal_ai_error(exc: BaseException) -> bool:
    """Is this a configuration/outage failure rather than bad content?

    Both the classifier and the analyser tolerate per-item failures, which is
    right for a malformed article and wrong for a rejected key. Measured: with
    an invalid DeepSeek key, `ContentClassifier.resolve` swallowed the
    `AuthenticationError`, fell back to the default profile with confidence 0,
    and the analyser then reported "Analyzed 41 items with AI" — the outage was
    absorbed one layer below the code that was supposed to notice it.

    The check is on the exception *type and text*, because the SDKs raise a
    family of them (`AuthenticationError`, `PermissionDeniedError`,
    `APIConnectionError`, a `RetryError` wrapping any of them) and this project
    should not import every provider SDK to name them.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        name = type(current).__name__
        if name in {
            "AuthenticationError",
            "PermissionDeniedError",
            "APIConnectionError",
            "NotFoundError",
            "RateLimitError",
        }:
            return True
        text = str(current).lower()
        if any(
            marker in text
            for marker in (
                "authenticationerror",
                "authentication",
                "invalid api key",
                "incorrect api key",
                "api key",
                "unauthorized",
                "permission denied",
            )
        ):
            return True
        # tenacity wraps the cause in a RetryError whose message is only the
        # future's repr, so follow `__cause__` explicitly.
        current = current.__cause__ or current.__context__
    return False


class AnalysisUnavailable(RuntimeError):
    """Every item in a batch failed to analyse, so the cause is not the items.

    A per-item failure is expected noise and is recorded on the item itself. All
    items failing means the key, endpoint or model is wrong, and continuing
    produces a run that scores nothing while reporting success.
    """


def _reason(exc: BaseException) -> str:
    """The first sentence a human can act on, unwrapped from tenacity."""
    seen: set[int] = set()
    current: BaseException | None = exc
    last = str(exc)
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = str(current)
        if text and "RetryError" not in text:
            last = text
        current = current.__cause__ or current.__context__
    return last

class ContentAnalyzer:
    """Analyzes content items using AI to determine importance."""

    def __init__(
        self,
        ai_client: AIClient,
        profiles: ProfileRegistry,
        console: Optional[Console] = None,
    ):
        self.client = ai_client
        self.profiles = profiles
        self.classifier = ContentClassifier(ai_client, profiles)
        self.console = console or Console(stderr=True)

    @staticmethod
    def _parse_json_response(response: str) -> Optional[dict]:
        """Try multiple strategies to extract a JSON object from an AI response.

        Returns the parsed dict, or None if all strategies fail.
        """
        return parse_json_response(response)

    def _get_throttle_sec(self) -> float:
        """Return the configured inter-item throttle, clamped to zero or above."""
        config = getattr(self.client, "config", None)
        throttle_sec = getattr(config, "throttle_sec", DEFAULT_THROTTLE_SEC)
        return max(throttle_sec, 0.0)

    def _get_concurrency(self) -> int:
        """Return the configured analysis concurrency, clamped to 1 or above."""
        config = getattr(self.client, "config", None)
        concurrency = getattr(config, "analysis_concurrency", 1)
        return max(concurrency, 1)

    async def analyze_batch(self, items: List[ContentItem]) -> List[ContentItem]:
        throttle_sec = self._get_throttle_sec()
        concurrency = self._get_concurrency()
        semaphore = asyncio.Semaphore(concurrency)
        # Failures are per-item on purpose: one unparseable article must not
        # abort a batch of forty. But when *every* item fails, the cause is
        # never the items — it is the key, the endpoint or the model — and the
        # caller has to hear about it. Measured: with a rejected API key, 41 of
        # 41 items failed with AuthenticationError, the pipeline scored nothing,
        # selected nothing, and still printed "Analyzed 41 items with AI" and
        # "completed successfully" with exit code 0.
        failures: List[BaseException] = []

        async def _process(item: ContentItem, index: int, progress_task) -> ContentItem:
            async with semaphore:
                try:
                    await self._analyze_item(item)
                except Exception as e:
                    if _is_fatal_ai_error(e):
                        # An auth/connectivity failure is not a property of this
                        # item; counting it per-item is how a total outage came
                        # to look like a successful run. Wrapped so the caller
                        # gets one readable sentence instead of tenacity's
                        # `RetryError[<Future ...>]`, whose message names neither
                        # the cause nor the repair.
                        raise AnalysisUnavailable(
                            "AI analysis aborted at %s: %s" % (item.id, _reason(e))
                        ) from e
                    failures.append(e)
                    logger.error("Error analyzing item %s: %s", item.id, e)
                    if item.processing:
                        item.processing.analysis = ContentAnalysis(
                            score=None,
                            reason="Analysis failed",
                            summary=item.title,
                        )
                if throttle_sec > 0 and index < len(items) - 1:
                    await asyncio.sleep(throttle_sec)
            progress.advance(progress_task)
            return item

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            transient=True,
            console=self.console,
        ) as progress:
            task = progress.add_task("Analyzing", total=len(items))
            coros = [
                _process(item, i, task) for i, item in enumerate(items)
            ]
            analyzed_items = await asyncio.gather(*coros)

        if items and len(failures) == len(items):
            # Every item failed: this is an outage, not noisy data. Re-raise the
            # first cause so the pipeline stops with a real reason instead of
            # reporting a successful run that produced nothing.
            raise AnalysisUnavailable(
                "%d/%d items failed to analyse; first error: %s"
                % (len(failures), len(items), failures[0])
            ) from failures[0]

        return analyzed_items

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(min=2, max=10)
    )
    async def _analyze_item(self, item: ContentItem) -> None:
        """Analyze a single content item.

        Args:
            item: Content item to analyze (modified in-place)
        """
        profile = await self.classifier.resolve(item)
        if item.processing:
            item.processing.artifacts.clear()

        content_parts = split_item_content(item)
        selected_content = select_content(
            content_parts.main,
            profile.definition.content.analysis_max_chars,
            profile.definition.content.sampling,
        )
        content_section = f"Content: {selected_content}" if selected_content else ""

        # Prepare discussion section (comments, engagement)
        discussion_parts = []
        if content_parts.comments:
            discussion_parts.append(
                f"Community Comments:\n{content_parts.comments[:1500]}"
            )

        meta = item.metadata
        engagement_items = []
        if meta.get("score"):
            engagement_items.append(f"score: {meta['score']}")
        if meta.get("descendants"):
            engagement_items.append(f"{meta['descendants']} comments")
        if meta.get("favorite_count"):
            engagement_items.append(f"{meta['favorite_count']} likes")
        if meta.get("retweet_count"):
            engagement_items.append(f"{meta['retweet_count']} retweets")
        if meta.get("reply_count"):
            engagement_items.append(f"{meta['reply_count']} replies")
        if meta.get("views"):
            engagement_items.append(f"{meta['views']} views")
        if meta.get("bookmarks"):
            engagement_items.append(f"{meta['bookmarks']} bookmarks")
        if meta.get("upvote_ratio"):
            engagement_items.append(f"upvote ratio: {meta['upvote_ratio']:.0%}")
        if engagement_items:
            discussion_parts.append(f"Engagement: {', '.join(engagement_items)}")
        if meta.get("discussion_url"):
            discussion_parts.append(f"Discussion: {meta['discussion_url']}")
        if meta.get("community_note"):
            discussion_parts.append(f"Community Note: {meta['community_note']}")

        discussion_section = "\n".join(discussion_parts) if discussion_parts else ""

        # Generate user prompt
        user_prompt = analysis_user_prompt(item, content_section, discussion_section)

        # Get AI completion
        response = await self.client.complete(
            system=analysis_system_prompt(profile),
            user=user_prompt,
        )

        result, failure = self._validate_analysis_response(response)
        if result is None:
            repair_response = await self.client.complete(
                system=analysis_system_prompt(profile),
                user=(
                    user_prompt
                    + "\n\nYour previous response did not satisfy the output contract "
                    f"({failure}). Analyze the item again and return only the required JSON object."
                ),
                temperature=0,
            )
            result, failure = self._validate_analysis_response(repair_response)

        if result is None:
            logger.warning(
                "Could not parse analysis response for %s after one repair attempt (%s), using defaults",
                item.id,
                failure,
            )
            if item.processing:
                item.processing.analysis = ContentAnalysis(
                    score=None,
                    reason="Analysis response parse failed",
                    summary=item.title,
                )
            return

        if item.processing:
            item.processing.analysis = result

    @classmethod
    def _validate_analysis_response(
        cls,
        response: str,
    ) -> tuple[Optional[ContentAnalysis], str]:
        parsed = cls._parse_json_response(response)
        if not isinstance(parsed, dict):
            return None, "response was not a JSON object"
        try:
            result = ContentAnalysis.model_validate(parsed)
        except ValidationError as exc:
            first_error = exc.errors(include_url=False)[0]
            location = ".".join(str(part) for part in first_error["loc"])
            return None, f"invalid field {location or '<root>'}: {first_error['type']}"
        if result.score is None:
            return None, "score is required by the analysis contract"
        return result, ""
