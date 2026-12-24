"""Core data models for Periscope."""

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Annotated, Literal, Optional, List, Dict, Any, NamedTuple, Union
from pydantic import BaseModel, ConfigDict, HttpUrl, Field, field_validator, model_validator


class SourceType(str, Enum):
    """Supported information source types."""

    GITHUB = "github"
    HACKERNEWS = "hackernews"
    RSS = "rss"
    REDDIT = "reddit"
    TELEGRAM = "telegram"
    TWITTER = "twitter"
    OPENBB = "openbb"
    OSSINSIGHT = "ossinsight"
    GDELT = "gdelt"
    GOOGLE_NEWS = "google_news"
    BILIBILI = "bilibili"
    V2EX = "v2ex"
    DISCOURSE = "discourse"
    YOUTUBE = "youtube"


class SourceDefinition(NamedTuple):
    """How a top-level source is represented in SourcesConfig."""

    config_field: str
    config_is_list: bool = False
    item_fields: tuple[str, ...] = ()


SourceKind = Literal["official", "forum", "ugc_social", "aggregator", "search_engine"]


@dataclass(frozen=True)
class RateLimit:
    """How politely one host may be polled."""

    requests: int = 1
    per_seconds: float = 2.0
    jitter: float = 0.3  # +/-30%, so the interval is not a fingerprint


@dataclass(frozen=True)
class SourceSpec:
    """Everything a source is, minus the code that fetches it.

    Pure metadata on purpose: `models.py` must not import scrapers (they all
    import models), so the key -> class binding lives in
    `src/sources/registry.py`. `credibility_prior` is a hand-set constant in
    P0; P1 calibrates it against the human-labelled verdicts.
    """

    key: str
    label: str
    kind: SourceKind
    credibility_prior: float
    login_required: bool
    editorial_gate: bool
    time_basis_default: Literal["published", "crawled", "unknown"]
    rate_limit: Optional[RateLimit]
    config_field: str
    config_is_list: bool = False
    item_fields: tuple = ()


_GENTLE = RateLimit(requests=1, per_seconds=2.0)

SOURCE_SPECS: tuple = (
    SourceSpec("github", "GitHub", "official", 0.75, False, True, "published",
               None, "github", config_is_list=True),
    SourceSpec("hackernews", "Hacker News", "forum", 0.50, False, False, "published",
               _GENTLE, "hackernews"),
    SourceSpec("rss", "RSS Feeds", "official", 0.70, False, True, "published",
               None, "rss", config_is_list=True),
    SourceSpec("reddit", "Reddit", "ugc_social", 0.40, False, False, "published",
               _GENTLE, "reddit", item_fields=("subreddits", "users")),
    SourceSpec("telegram", "Telegram", "official", 0.55, False, False, "published",
               _GENTLE, "telegram", item_fields=("channels",)),
    SourceSpec("twitter", "Twitter", "ugc_social", 0.40, False, False, "published",
               None, "twitter", item_fields=("users", "keywords")),
    SourceSpec("openbb", "OpenBB", "aggregator", 0.60, False, True, "published",
               None, "openbb", item_fields=("watchlists",)),
    SourceSpec("ossinsight", "OSS Insight", "aggregator", 0.60, False, True, "published",
               None, "ossinsight"),
    SourceSpec("gdelt", "GDELT", "aggregator", 0.55, False, True, "published",
               None, "gdelt"),
    SourceSpec("google_news", "Google News", "aggregator", 0.55, False, True, "published",
               None, "google_news"),
    SourceSpec("bilibili", "Bilibili", "ugc_social", 0.35, False, False, "published",
               _GENTLE, "bilibili"),
    SourceSpec("v2ex", "V2EX", "forum", 0.45, False, False, "published",
               _GENTLE, "v2ex"),
    SourceSpec("discourse", "Discourse", "forum", 0.50, False, False, "published",
               _GENTLE, "discourse", item_fields=("sites",)),
    SourceSpec("youtube", "YouTube", "official", 0.60, False, False, "published",
               None, "youtube", item_fields=("channels",)),
)

SOURCE_REGISTRY = {
    spec.key: SourceDefinition(spec.config_field, spec.config_is_list, spec.item_fields)
    for spec in SOURCE_SPECS
}

ProfileRoute = Optional[Union[str, List[str]]]


class ClassificationResult(BaseModel):
    """Resolved processing profile for a content item."""

    profile: str
    method: Literal["source_override", "ai_match"]
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    reason: Optional[str] = None


class ContentAnalysis(BaseModel):
    """Profile-driven first-pass analysis."""

    score: Optional[float] = Field(default=None, ge=0, le=10, allow_inf_nan=False)
    reason: str
    summary: str
    tags: List[str] = Field(default_factory=list)


class ArtifactSource(BaseModel):
    """External source used while producing an artifact."""

    id: str
    title: str
    url: str


class ContentBlock(BaseModel):
    """A renderable section produced by an enrichment profile."""

    id: str
    type: Literal["section"] = "section"
    title: str
    content: str
    source_refs: List[str] = Field(default_factory=list)
    primary: bool = False


class ContentArtifact(BaseModel):
    """Localized, profile-defined enriched content."""

    language: str
    title: str
    blocks: List[ContentBlock] = Field(default_factory=list)
    sources: List[ArtifactSource] = Field(default_factory=list)


class ProcessingResult(BaseModel):
    """All AI processing state for a content item."""

    classification: ClassificationResult
    analysis: Optional[ContentAnalysis] = None
    artifacts: Dict[str, ContentArtifact] = Field(default_factory=dict)


TimeBasis = Literal["published", "crawled", "unknown"]
SectionProvenance = Literal[
    "author", "transcript", "ocr", "vlm", "legacy_marker", "manual_export"
]


class Section(BaseModel):
    """One authored block of an item body, tagged with its authorship tier.

    Tiering used to be recovered by scanning `content` for five literal
    Chinese marker strings. That silently promoted crowd text to
    author-written whenever a scraper used any other separator, so the tier
    now travels with the text instead of being inferred from it.
    """

    model_config = ConfigDict(extra="forbid")

    tier: Literal["primary", "community"]
    text: str
    author: Optional[str] = None
    provenance: SectionProvenance = "author"
    asserted: bool = True
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    locator: Optional[str] = None
    meta: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _vlm_never_asserts(self) -> "Section":
        """A description of a picture is not something the author asserted.

        spec §7 allows VLM captions as leads and forbids them from claim
        extraction. Leaving that to each scraper would mean one forgotten
        keyword argument turns a guessed caption into an atomic claim about the
        world, so the exclusion lives in the type instead.
        """
        if self.provenance == "vlm" and self.asserted:
            self.asserted = False
        return self


def sections_to_content(sections: List[Section]) -> str:
    """Flatten sections into the legacy single-string body.

    Community blocks keep an `@author` prefix: `items_fts` indexes this
    string and the panel renders it, so dropping attribution would make a
    stranger's reply read like the author's own words.
    """
    parts: List[str] = []
    for section in sections:
        text = section.text.strip()
        if not text:
            continue
        if section.tier == "community" and section.author:
            parts.append(f"- @{section.author}: {text}")
        else:
            parts.append(text)
    return "\n\n".join(parts)


class ContentItem(BaseModel):
    """Unified content item model from any source."""

    model_config = ConfigDict(extra="forbid")

    id: str  # Format: {source}:{subtype}:{native_id}
    source_type: SourceType
    title: str
    url: Optional[HttpUrl] = None  # display only; `locator` is the identity
    locator: str = ""  # stable id: a URL, or "tieba:p/123", "xhs:note:abc"
    content: Optional[str] = None
    author: Optional[str] = None
    published_at: Optional[datetime] = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    time_basis: TimeBasis = "published"
    sections: List[Section] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    profile: ProfileRoute = None
    processing: Optional[ProcessingResult] = None

    @model_validator(mode="after")
    def _normalise_identity_and_time(self) -> "ContentItem":
        """Fill the two fields the storage schema cannot make optional.

        `items.url` and `items.published_at` are NOT NULL in SQLite, and
        `idx_items_published` plus every time-ordered query depends on that.
        Normalising here means no consumer ever sees None, and a source with
        no canonical URL or no publish time stops being silently dropped.
        """
        if not self.locator:
            if self.url is None:
                raise ValueError("ContentItem needs either url or locator")
            self.locator = str(self.url)
        if self.published_at is None:
            self.published_at = self.fetched_at
            if self.time_basis == "published":
                # Only the untouched default gets downgraded: a scraper that
                # deliberately declares "crawled" knows something we do not.
                self.time_basis = "unknown"
        self.rebuild_content()
        return self

    def rebuild_content(self) -> None:
        """Re-derive `content` after `sections` was mutated in place."""
        if self.sections:
            self.content = sections_to_content(self.sections)

    @property
    def citation_url(self) -> str:
        """Best available link for prompts, reports and webhook payloads."""
        return str(self.url) if self.url is not None else self.locator


class AIProvider(str, Enum):
    """Supported AI providers."""

    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    AZURE = "azure"
    ALI = "ali"
    GEMINI = "gemini"
    DOUBAO = "doubao"
    MINIMAX = "minimax"
    DEEPSEEK = "deepseek"
    OLLAMA = "ollama"
    AGNES = "agnes"


# Provider-specific defaults used by setup and provider-chain expansion.
AI_PROVIDER_DEFAULTS = {
    AIProvider.ANTHROPIC: {
        "model": "claude-3-5-sonnet-20241022",
        "api_key_env": "ANTHROPIC_API_KEY",
        "base_url": None,
    },
    AIProvider.OPENAI: {
        "model": "gpt-4",
        "api_key_env": "OPENAI_API_KEY",
        "base_url": None,
    },
    AIProvider.AZURE: {
        "model": "gpt-4",
        "api_key_env": "AZURE_OPENAI_API_KEY",
        "base_url": None,
        "azure_endpoint_env": "AZURE_OPENAI_ENDPOINT",
        "api_version": "2024-10-21",
    },
    AIProvider.ALI: {
        "model": "qwen-plus",
        "api_key_env": "DASHSCOPE_API_KEY",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    },
    AIProvider.GEMINI: {
        "model": "gemini-1.5-flash",
        "api_key_env": "GOOGLE_API_KEY",
        "base_url": None,
    },
    AIProvider.DOUBAO: {
        "model": "doubao-pro-32k",
        "api_key_env": "DOUBAO_API_KEY",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
    },
    AIProvider.MINIMAX: {
        "model": "MiniMax-M3",
        "api_key_env": "MINIMAX_API_KEY",
        "base_url": "https://api.minimax.io/v1",
    },
    AIProvider.DEEPSEEK: {
        "model": "deepseek-chat",
        "api_key_env": "DEEPSEEK_API_KEY",
        "base_url": "https://api.deepseek.com",
    },
    AIProvider.OLLAMA: {
        "model": "llama3.1",
        "api_key_env": "",
        "base_url": "http://localhost:11434/v1",
    },
    AIProvider.AGNES: {
        "model": "agnes-2.5-flash",
        "api_key_env": "AGNES_API_KEY",
        "base_url": "https://apihub.agnes-ai.com/v1",
    },
    # No static key: the sid is read from the WPS login state at call time, so
    # `api_key_env` stays empty on purpose (like ollama) rather than naming a
    # variable nobody can set.
}


class AIConfig(BaseModel):
    """AI client configuration."""

    provider: AIProvider
    provider_chain: Optional[str] = None
    model: str
    base_url: Optional[str] = None
    api_key_env: str
    temperature: float = 0.3
    max_tokens: int = 4096
    throttle_sec: float = 0.0
    analysis_concurrency: int = 1
    enrichment_concurrency: int = 1
    languages: List[str] = Field(default_factory=lambda: ["en"])
    # Azure OpenAI specific; required when provider == AZURE
    azure_endpoint_env: Optional[str] = None
    api_version: Optional[str] = None

    @field_validator("languages")
    @classmethod
    def validate_languages(cls, languages: List[str]) -> List[str]:
        """Allow conventional language tags while excluding path syntax."""
        language_tag = re.compile(r"^[A-Za-z]{2,8}(?:[-_][A-Za-z0-9]{1,8})*$")
        invalid = [language for language in languages if not language_tag.fullmatch(language)]
        if invalid:
            raise ValueError(f"invalid language code: {invalid[0]!r}")
        return languages


class GitHubSourceConfig(BaseModel):
    """GitHub source configuration."""

    type: str  # "user_events", "repo_releases", etc.
    username: Optional[str] = None
    owner: Optional[str] = None
    repo: Optional[str] = None
    enabled: bool = True
    category: Optional[str] = None
    profile: ProfileRoute = None


class HackerNewsConfig(BaseModel):
    """Hacker News configuration."""

    enabled: bool = True
    fetch_top_stories: int = 30
    min_score: int = 100
    category: Optional[str] = None
    profile: ProfileRoute = None


class ExtractorType(str, Enum):
    TRAFILATURA = "trafilatura"


class TrafilaturaExtractorConfig(BaseModel):
    type: Literal[ExtractorType.TRAFILATURA] = ExtractorType.TRAFILATURA
    favor_precision: bool = False
    favor_recall: bool = False


ExtractorConfig = Annotated[
    Union[TrafilaturaExtractorConfig],
    Field(discriminator="type"),
]


class RSSSourceConfig(BaseModel):
    """RSS feed source configuration."""

    name: str
    url: HttpUrl
    enabled: bool = True
    category: Optional[str] = None
    content_extractor: Optional[str] = None
    profile: ProfileRoute = None


class RedditSubredditConfig(BaseModel):
    """Configuration for monitoring a specific subreddit."""

    subreddit: str
    enabled: bool = True
    sort: str = "hot"  # hot, new, top, rising
    time_filter: str = (
        "day"  # hour, day, week, month, year, all (only for top/controversial)
    )
    fetch_limit: int = 25
    min_score: int = 10
    category: Optional[str] = None
    profile: ProfileRoute = None


class RedditUserConfig(BaseModel):
    """Configuration for monitoring a specific Reddit user."""

    username: str  # without u/ prefix
    enabled: bool = True
    sort: str = "new"
    fetch_limit: int = 10
    category: Optional[str] = None
    profile: ProfileRoute = None


class RedditConfig(BaseModel):
    """Reddit source configuration."""

    enabled: bool = True
    subreddits: List[RedditSubredditConfig] = Field(default_factory=list)
    users: List[RedditUserConfig] = Field(default_factory=list)
    fetch_comments: int = 5  # top comments per post, 0 to disable


class TelegramChannelConfig(BaseModel):
    """Configuration for monitoring a specific Telegram channel."""

    channel: str  # channel username, e.g. "zaihuapd"
    enabled: bool = True
    fetch_limit: int = 20
    category: Optional[str] = None
    profile: ProfileRoute = None


class TelegramConfig(BaseModel):
    """Telegram source configuration."""

    enabled: bool = True
    channels: List[TelegramChannelConfig] = Field(default_factory=list)


class TwitterConfig(BaseModel):
    """Twitter source configuration.

    Two modes are supported:
    - "apify": Use Apify scweet actor (requires APIFY_TOKEN, more reliable)
    - "playwright": Use Playwright + browser cookies (free, no token needed)

    `keywords` uses Apify search mode. Playwright logs a warning and skips them.
    """

    enabled: bool = True
    mode: str = "apify"  # "apify" or "playwright"
    users: List[str] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    fetch_limit: int = 10
    category: Optional[str] = None
    profile: ProfileRoute = None
    fetch_reply_text: bool = False
    max_replies_per_tweet: int = 3
    max_tweets_to_expand: int = 10
    reply_min_likes: int = 0
    # Apify settings (used when mode == "apify")
    apify_token_env: str = "APIFY_TOKEN"
    actor_id: str = "altimis~scweet"
    # Playwright settings (used when mode == "playwright")
    cookie_dir: str = "data"
    cookie_file_pattern: str = "x_cookies_*.json"


class OpenBBWatchlist(BaseModel):
    """A named watchlist of tickers fetched from one OpenBB provider.

    Each watchlist produces one news.company() call per run, so group
    symbols by provider rather than creating one watchlist per symbol.
    """

    name: str
    symbols: List[str] = Field(default_factory=list)
    enabled: bool = True
    provider: str = "yfinance"
    fetch_limit: int = 20
    category: Optional[str] = None
    profile: ProfileRoute = None


class OpenBBConfig(BaseModel):
    """OpenBB Platform source configuration.

    Uses the installed `openbb` SDK to fetch news and filings for a set of
    tickers. The SDK is an optional dependency; if it is not installed the
    scraper will no-op with a console warning rather than crash the run.

    Provider credentials (FMP, Benzinga, Polygon, Intrinio, Tiingo, etc.)
    are resolved by openbb from environment variables / its own user
    settings file, so Periscope does not need to pass them explicitly.
    """

    enabled: bool = True
    watchlists: List[OpenBBWatchlist] = Field(default_factory=list)
    fetch_filings: bool = False
    filings_provider: str = "sec"


class OSSInsightConfig(BaseModel):
    """OSS Insight trending repos source configuration.

    Pulls top star-gain repositories from the OSS Insight public API and
    emits them as ContentItems. Optional `keywords` filter limits results
    to repos whose description, repo name, or collection names contain at
    least one of the listed substrings (case-insensitive). Leave
    `keywords` empty to ingest everything trending in the configured
    languages.
    """

    enabled: bool = False
    period: str = "past_24_hours"  # past_24_hours, past_28_days
    languages: List[str] = Field(
        default_factory=lambda: ["All", "Python", "TypeScript"]
    )
    keywords: List[str] = Field(default_factory=list)
    min_stars: int = 5
    max_items: int = 30
    category: Optional[str] = None
    profile: ProfileRoute = None


class GDELTConfig(BaseModel):
    """GDELT 2.0 DOC API source configuration.

    Queries the key-less GDELT DOC API
    (https://api.gdeltproject.org/api/v2/doc/doc) for recent news articles
    matching a search query and emits them as ContentItems. No API key is
    required. The DOC API caps results at 250 records per request, so keep
    `max_records` modest.
    """

    enabled: bool = False
    query: str = "artificial intelligence"
    mode: str = "ArtList"
    max_records: int = 75  # GDELT DOC API caps at 250; keep modest
    timespan: Optional[str] = None  # e.g. "24h"; overrides since-derived window
    language: Optional[str] = None  # sourcelang filter, e.g. "english"; None = no filter
    country: Optional[str] = None  # sourcecountry filter; None = no filter
    category: Optional[str] = None  # Periscope category label for downstream grouping
    profile: ProfileRoute = None


class GoogleNewsConfig(BaseModel):
    """Google News RSS search source configuration.

    Builds Google News RSS search URLs
    (https://news.google.com/rss/search) for a query and parses the
    resulting feed via feedparser. No API key is required.
    """

    enabled: bool = False
    query: str = "artificial intelligence"
    language: str = "en"  # hl
    country: str = "US"  # gl
    ceid: Optional[str] = None  # when None scraper derives it as "{country}:{language}"
    max_results: int = 100  # cap ~100
    category: Optional[str] = None
    profile: ProfileRoute = None


class V2EXConfig(BaseModel):
    """V2EX source configuration (official key-less API).

    `base_url` may point at www.v2ex.com or a reachable mirror such as
    https://global.v2ex.co.
    """

    enabled: bool = False
    base_url: str = "https://global.v2ex.co"
    nodes: List[str] = Field(default_factory=list)  # node slugs, e.g. ["programmer"]
    fetch_hot: bool = True
    fetch_replies: int = 10  # first N replies per topic, 0 to disable
    expand_topics: int = 15  # max topics to expand replies for
    category: Optional[str] = None
    profile: ProfileRoute = None


class DiscourseSiteConfig(BaseModel):
    """One Discourse instance to monitor."""

    base_url: str  # e.g. https://users.rust-lang.org
    name: Optional[str] = None  # short label; defaults to the hostname
    tags: List[str] = Field(default_factory=list)  # keep topics with any of these tags
    max_topics: Optional[int] = None  # per-site cap override
    enabled: bool = True
    category: Optional[str] = None
    profile: ProfileRoute = None


class DiscourseConfig(BaseModel):
    """Discourse forum family source configuration."""

    enabled: bool = False
    sites: List[DiscourseSiteConfig] = Field(default_factory=list)
    max_topics_per_site: int = 10
    fetch_replies: int = 5  # follow-up posts appended as discussion
    post_chars: int = 1200  # truncate each post body


class BilibiliConfig(BaseModel):
    """Bilibili popular-videos source configuration.

    Uses the key-less web-interface popular API and attaches top comments
    (评论区) as discussion content for each video.
    """

    enabled: bool = False
    max_videos: int = 20
    min_views: int = 0
    fetch_comments: int = 8  # top comments per video, 0 to disable
    transcript_chars: int = 2000  # max CC-subtitle chars to inline, 0 to disable
    category: Optional[str] = None
    profile: ProfileRoute = None


class YouTubeChannelConfig(BaseModel):
    """One YouTube channel to watch, via its official public atom feed."""

    name: str  # display label
    channel_id: str = ""  # UC... — the only reliably supported handle
    handle: str = ""  # @handle, informational fallback label
    feed_url: str = ""  # explicit atom feed override
    enabled: bool = True


class YouTubeConfig(BaseModel):
    """YouTube source configuration (key-less official channel feeds).

    Only https://www.youtube.com/feeds/videos.xml?channel_id=... is
    requested — one GET per channel per run. No page scraping, no
    signing, no caption endpoints.
    """

    enabled: bool = False
    channels: List[YouTubeChannelConfig] = Field(default_factory=list)
    max_videos: int = 20  # per-channel cap on entries kept
    category: Optional[str] = None
    profile: ProfileRoute = None


class CorpusConfig(BaseModel):
    """Persistent evidence corpus (Periscope addition over Periscope).

    When enabled, every fetched item is stored in a local SQLite database
    with FTS5 full-text search and SimHash near-duplicate clustering, so
    knowledge accumulates across runs instead of being rebuilt daily.
    """

    enabled: bool = True
    path: str = "corpus.db"  # relative to the data directory
    cluster_max_distance: int = 3  # Hamming bits; <=3 ≈ near-identical
    cluster_lookback_rows: int = 500  # rows re-grouped per run


class AnalysisConfig(BaseModel):
    """Claim-level correctness analysis (Phase C).

    Extraction and grading are the only LLM steps and both are budget-
    bounded per run; evidence linking and independence counting are
    deterministic and free.
    """

    enabled: bool = True
    max_claims_per_item: int = 5
    evidence_per_claim: int = 6
    grade_min_sources: int = 2  # >= N independent sources before grading
    # P1 triage gate: T(claim) must clear this before an LLM call is spent on
    # it. 0 disables the trust gate and reproduces the count-only predicate.
    triage_min_trust: float = 0.0
    # The `supported` gate's cut point (spec 5.2.2). `None` keeps the hand prior
    # in `trust.Thresholds`; a number here is where a calibrated theta from
    # `scripts/eval_claims.py --score` lands. Nothing is calibrated until the
    # human labels exist, so configuring nothing must keep saying so.
    # The fitted pair also carries a `triage` number, but the floor that
    # actually decides whether an LLM call gets spent is `triage_min_trust`
    # above - so apply the suggestion there, not through a second knob that
    # nothing reads.
    supported_min_trust: Optional[float] = None
    same_family_prior: Optional[float] = None
    same_family_publishers: Optional[int] = None
    grade_budget_per_run: int = 8  # LLM calls reserved for grading
    extract_top_items: int = 12  # analyse at most this many new items/run
    item_content_chars: int = 3500
    # Only author-written text may carry a claim; replies/comments/floors are
    # leads, not evidence. Set False to reproduce the pre-tiering behaviour.
    claimable_only: bool = True


class ResearchConfig(BaseModel):
    """Long-session research loop (Phase D).

    Evidence gathering is deterministic and free; only decompose/answer/
    revise touch the LLM, bounded per invocation by planner_budget.
    """

    enabled: bool = True
    evidence_per_question: int = 8
    max_evidence_chars: int = 700
    planner_budget_per_invocation: int = 12
    claimable_only: bool = True  # replies/comments are leads, never evidence
    # Widening the search is how a noisy, wide corpus pays off: keep looking
    # with cheaper/other moves before declaring a sub-question unanswerable.
    max_retrieval_rounds: int = 3
    min_evidence_for_answer: int = 3
    # Report skeleton: "auto" infers 背景调查/市场调研/方法探索 from the main
    # question, a name forces one, "flat" keeps the original flat list.
    report_template: str = "auto"


class RetrievalConfig(BaseModel):
    """Evidence retrieval policy (Phase F2).

    The lexical leg is always on and free. Expansion costs one cached LLM call
    per sub-question; the semantic leg is off unless a model name is given,
    because an OpenAI-compatible hub may or may not serve /embeddings.
    """

    query_expansion: bool = True
    expansion_max_terms: int = 4
    semantic: bool = False
    embedding_model: str = ""
    embedding_base_url: str = ""
    embedding_api_key_env: str = ""
    semantic_top_k: int = 30
    index_batch_size: int = 16
    # When a sub-question cannot be answered from what is already stored, the
    # research loop may ask the key-less search sources (GDELT / Google News)
    # for that question once, and feed the result into the corpus. Off by
    # default: it reaches the network mid-session, so it must be a choice.
    on_demand_collection: bool = False


class SourcesConfig(BaseModel):
    """All sources configuration."""

    github: List[GitHubSourceConfig] = Field(default_factory=list)
    hackernews: HackerNewsConfig = Field(default_factory=HackerNewsConfig)
    rss: List[RSSSourceConfig] = Field(default_factory=list)
    reddit: RedditConfig = Field(default_factory=RedditConfig)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    twitter: Optional[TwitterConfig] = None
    openbb: Optional[OpenBBConfig] = None
    ossinsight: OSSInsightConfig = Field(default_factory=OSSInsightConfig)
    gdelt: Optional[GDELTConfig] = None
    google_news: Optional[GoogleNewsConfig] = None
    bilibili: Optional[BilibiliConfig] = None
    v2ex: Optional[V2EXConfig] = None
    discourse: Optional[DiscourseConfig] = None
    youtube: Optional[YouTubeConfig] = None


class WebhookConfig(BaseModel):
    """Webhook notification configuration."""

    url_env: Optional[str] = (
        None  # Environment variable name containing the webhook URL
    )
    request_body: Optional[Union[str, dict, list]] = (
        None  # POST body: real JSON object or string with #{key} placeholders; if empty, will use GET
    )
    headers: Optional[str] = None  # Custom headers, "Key: Value" per line
    delivery: str = "summary"  # summary, or summary_and_items
    overview_position: str = "first"  # For summary_and_items: first, or last
    platform: str = "generic"  # generic, feishu, lark, dingtalk, slack, discord
    layout: str = "markdown"  # markdown, or collapsible
    fallback_layout: str = (
        "markdown"  # Layout to use when the requested layout is unsupported
    )
    languages: Optional[List[str]] = (
        None  # Optional language filter for webhook delivery; defaults to all AI languages
    )
    enabled: bool = False

    @field_validator("delivery")
    @classmethod
    def validate_delivery(cls, v: str) -> str:
        allowed = {"summary", "summary_and_items"}
        if v not in allowed:
            raise ValueError(f"webhook.delivery must be one of {allowed}, got '{v}'")
        return v

    @field_validator("platform")
    @classmethod
    def validate_platform(cls, v: str) -> str:
        allowed = {"generic", "feishu", "lark", "dingtalk", "slack", "discord"}
        if v not in allowed:
            raise ValueError(f"webhook.platform must be one of {allowed}, got '{v}'")
        return v

    @field_validator("layout")
    @classmethod
    def validate_layout(cls, v: str) -> str:
        allowed = {"markdown", "collapsible"}
        if v not in allowed:
            raise ValueError(f"webhook.layout must be one of {allowed}, got '{v}'")
        return v

    @field_validator("fallback_layout")
    @classmethod
    def validate_fallback_layout(cls, v: str) -> str:
        allowed = {"markdown", "collapsible"}
        if v not in allowed:
            raise ValueError(
                f"webhook.fallback_layout must be one of {allowed}, got '{v}'"
            )
        return v

    @field_validator("overview_position")
    @classmethod
    def validate_overview_position(cls, v: str) -> str:
        allowed = {"first", "last"}
        if v not in allowed:
            raise ValueError(
                f"webhook.overview_position must be one of {allowed}, got '{v}'"
            )
        return v


class WeChatConfig(BaseModel):
    """Optional iLink delivery; credentials live in the data directory's session file."""

    enabled: bool = False
    languages: Optional[List[str]] = None
    chunk_size: int = Field(default=4000, gt=0, le=4000)


class EmailConfig(BaseModel):
    """Email configuration for updates/subscriptions."""

    imap_server: str
    imap_port: int = 993
    imap_enabled: bool = True
    smtp_server: str
    smtp_port: int = 465
    smtp_username: Optional[str] = None
    email_address: str
    password_env: str = "EMAIL_PASSWORD"
    sender_name: str = "Periscope Daily"
    subscribe_keyword: str = "SUBSCRIBE"
    unsubscribe_keyword: str = "UNSUBSCRIBE"
    enabled: bool = False


class CategoryGroupConfig(BaseModel):
    """A quota group containing one or more source categories."""

    name: Optional[str] = None
    limit: int = Field(gt=0)
    categories: List[str] = Field(min_length=1)


class ProfileSettingsConfig(BaseModel):
    """User preferences applied to a processing profile at runtime."""

    model_config = ConfigDict(extra="forbid")

    threshold: Optional[float] = Field(default=None, ge=0, le=10)
    topic_dedup: bool = True


class ProcessingConfig(BaseModel):
    """Profile discovery and fallback settings."""

    model_config = ConfigDict(extra="forbid")

    profiles_dir: str = "profiles"
    default_profile: str = "tech-news"
    profile_settings: Dict[str, ProfileSettingsConfig] = Field(default_factory=dict)


class DisplayConfig(BaseModel):
    """Controls terminal output presentation."""

    model_config = ConfigDict(extra="forbid")

    icon_style: Literal["emoji", "nerd", "ascii"] = "emoji"


class CollectionConfig(BaseModel):
    """Controls which source items are fetched."""

    model_config = ConfigDict(extra="forbid")

    time_window_hours: int = 24


class DigestConfig(BaseModel):
    """Controls grouping and limits in the final digest."""

    model_config = ConfigDict(extra="forbid")

    max_items: Optional[int] = Field(default=None, gt=0)
    category_groups: Dict[str, CategoryGroupConfig] = Field(default_factory=dict)
    default_group: str = "other"
    default_group_limit: Optional[int] = Field(default=None, gt=0)
    profile_order: List[str] = Field(default_factory=list)

    @field_validator("profile_order")
    @classmethod
    def validate_profile_order(cls, value: List[str]) -> List[str]:
        if any(not profile_id.strip() for profile_id in value):
            raise ValueError("digest.profile_order entries must be non-empty strings")
        if len(value) != len(set(value)):
            raise ValueError("digest.profile_order entries must be unique")
        return value


class Config(BaseModel):
    """Main configuration model."""

    model_config = ConfigDict(extra="forbid")

    ai: AIConfig
    sources: SourcesConfig
    collection: CollectionConfig = Field(default_factory=CollectionConfig)
    digest: DigestConfig = Field(default_factory=DigestConfig)
    processing: ProcessingConfig = Field(default_factory=ProcessingConfig)
    display: DisplayConfig = Field(default_factory=DisplayConfig)
    extractors: Dict[str, ExtractorConfig] = Field(default_factory=dict)
    email: Optional[EmailConfig] = None
    webhook: Optional[WebhookConfig] = None
    wechat: Optional[WeChatConfig] = None
    corpus: CorpusConfig = Field(default_factory=CorpusConfig)
    analysis: AnalysisConfig = Field(default_factory=AnalysisConfig)
    research: ResearchConfig = Field(default_factory=ResearchConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
