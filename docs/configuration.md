---
layout: default
title: Configuration Guide
---

# Configuration Guide

Periscope is configured through a `.env` file for secrets, a JSON file for runtime settings, and processing profiles for analysis and enrichment prompts. The JSON file defaults to `data/config.json`; profiles default to `profiles/`.

## Configuration Paths

`periscope`, `periscope-wizard`, `periscope-webhook`, and `periscope-wechat` all resolve configuration and state paths the same way:

| Option | Effect |
| --- | --- |
| `-d`, `--data-dir PATH` | Changes the state directory used for summaries, subscribers, and the default `<data-dir>/config.json` path. |
| `-c`, `--config PATH` | Uses an explicit config file without changing the state directory. |

```bash
uv run periscope --data-dir /srv/periscope
uv run periscope --config /etc/periscope/config.json
uv run periscope --data-dir /srv/periscope --config /etc/periscope/config.json
```

When both options are present, configuration is loaded from `--config`, while summaries and subscribers remain under `--data-dir`. Because this logic is identical across all three CLIs, passing the same `-d`/`-c` flags to each one keeps them pointed at the same files — for example, generating a config with `periscope-wizard --data-dir /srv/periscope`, then running `periscope --data-dir /srv/periscope` and testing with `periscope-webhook --data-dir /srv/periscope`.

Without either flag, all three default to `data/config.json`. To bootstrap a custom location without the wizard, initialize it manually:

```bash
mkdir -p /etc/periscope
cp data/config.example.json /etc/periscope/config.json
```

## Interactive Wizard

`periscope-wizard` asks about your interests and generates `data/config.json` from matched presets and, optionally, AI recommendations:

```bash
uv run periscope-wizard
```

| Option | Default | Description |
|--------|---------|-------------|
| `-d`, `--data-dir PATH` | `data` | Path to the data directory |
| `-c`, `--config PATH` | `<data-dir>/config.json` | Path to config file |
| `-l`, `--log-level LEVEL` | `WARNING` | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL) |

## Terminal Icons

The `display.icon_style` setting controls icons printed to the terminal:

```json
{
  "display": {
    "icon_style": "nerd"
  }
}
```

Supported styles:

| Value | Description |
| --- | --- |
| `emoji` | Color emoji icons. This is the default when `display` is omitted. |
| `nerd` | Monochrome Nerd Font icons. Requires a Nerd Font in the terminal. |
| `ascii` | ASCII-only markers for terminals without Unicode icon support. |

This setting affects terminal output only. Icons embedded in generated Markdown
and webhook message content are unchanged.

## Article Extractors

When a source carries only a summary (an RSS description, a search snippet), the
pipeline can fetch the article page and extract its body. `extractors` maps a
name to a configuration, and a source opts in by naming one:

```json
{
  "extractors": {
    "trafilatura": { "type": "trafilatura", "favor_recall": true }
  },
  "sources": {
    "rss": [
      {
        "name": "vLLM Blog",
        "url": "https://vllm.ai/blog/rss.xml",
        "content_extractor": "trafilatura"
      }
    ]
  }
}
```

| Field | Default | Description |
| --- | --- | --- |
| `type` | `trafilatura` | The only value today. |
| `favor_precision` | `false` | Prefer precision over recall when the page has several candidate blocks. |
| `favor_recall` | `false` | Prefer recall; keeps more text but may include navigation and boilerplate. |

`extractors` may be omitted entirely. The `trafilatura` entry is preloaded with
both flags `false`, so a source that names it in `content_extractor` works
without any `extractors` block — that is why `data/config.example.json` does not
carry one. Add the block only to change those two flags.

A source with no `content_extractor` keeps its summary; it is never extracted.
Extraction also runs through the same URL safety check as every other fetch, so
a private or non-public address is refused rather than fetched.

## Processing Profiles

Profiles define how to evaluate and present content; the runtime configuration
defines what you collect, how much you keep, and where it goes. Use `tech-news`
for events and context, `tech-blog` for engineering lessons, `finance-news` for
market developments, or `ai-creator` for content ideas.

The `processing` section controls profile discovery and the fallback used when
automatic matching cannot select a profile:

```json
{
  "processing": {
    "profiles_dir": "profiles",
    "default_profile": "tech-news",
    "profile_settings": {
      "tech-news": {
        "threshold": 7.0,
        "topic_dedup": true
      },
      "tech-blog": {
        "threshold": 4.0,
        "topic_dedup": false
      }
    }
  }
}
```

- `profiles_dir`: Directory containing one subdirectory per processing profile.
- `default_profile`: ID of a profile present in `profiles_dir`.
- `profile_settings`: User preferences keyed by profile ID. `threshold` accepts
  `0` through `10` or `null` for no score filter; `topic_dedup` defaults to
  `true`. Unknown profile IDs are rejected when Periscope starts.

Each profile owns its matching, analysis, and enrichment behavior. Runtime
filtering preferences stay in the main JSON configuration. See [Processing
Profiles](profiles.md) for the file layout, complete schema, source routing
rules, and block tool permissions.

## AI Providers

Configure which AI model analyzes and enriches your content.

`api_key_env` is always an environment variable name, not the API key value.
Store secrets in `.env` or your shell environment, then point `api_key_env` at
that variable:

```bash
OPENAI_API_KEY=sk-your-key
GOOGLE_API_KEY=your-gemini-key
```

When Periscope starts, environment variables have priority because
the active config file does not store the secret. For local VS Code runs, create
`.env` in the repository root and launch Periscope from that same root directory.

Common API key variable names:

| Provider | `api_key_env` value |
| --- | --- |
| Anthropic | `ANTHROPIC_API_KEY` |
| OpenAI | `OPENAI_API_KEY` |
| Azure OpenAI | `AZURE_OPENAI_API_KEY` |
| Gemini | `GOOGLE_API_KEY` |
| MiniMax | `MINIMAX_API_KEY` |
| Aliyun DashScope | `DASHSCOPE_API_KEY` |
| Doubao | `DOUBAO_API_KEY` |
| DeepSeek | `DEEPSEEK_API_KEY` |

**Anthropic Claude**:

```json
{
  "ai": {
    "provider": "anthropic",
    "model": "claude-sonnet-4.5-20250929",
    "api_key_env": "ANTHROPIC_API_KEY",
    "throttle_sec": 0
  }
}
```

**OpenAI**:

```json
{
  "ai": {
    "provider": "openai",
    "model": "gpt-4",
    "api_key_env": "OPENAI_API_KEY",
    "throttle_sec": 0
  }
}
```

**Gemini**:

```json
{
  "ai": {
    "provider": "gemini",
    "model": "gemini-2.0-flash",
    "api_key_env": "GOOGLE_API_KEY",
    "throttle_sec": 0
  }
}
```

**Azure OpenAI**:

```json
{
  "ai": {
    "provider": "azure",
    "model": "gpt-4o-production",
    "api_key_env": "AZURE_OPENAI_API_KEY",
    "azure_endpoint_env": "AZURE_OPENAI_ENDPOINT",
    "api_version": "2024-10-21",
    "throttle_sec": 0
  }
}
```

Set `AZURE_OPENAI_API_KEY` and `AZURE_OPENAI_ENDPOINT` in your `.env`. The `model` field should be your Azure deployment name, not just the base model family name.

**MiniMax**:

The built-in provider defaults to `MiniMax-M3` and the global
OpenAI-compatible endpoint:

```json
{
  "ai": {
    "provider": "minimax",
    "model": "MiniMax-M3",
    "api_key_env": "MINIMAX_API_KEY",
    "base_url": "https://api.minimax.io/v1",
    "throttle_sec": 0
  }
}
```

Available models: `MiniMax-M3`, `MiniMax-M2.7`, `MiniMax-M2.7-highspeed`.

Use the endpoint for your account region and preferred compatible API:

| Region | OpenAI-compatible base URL | Anthropic-compatible base URL |
| --- | --- | --- |
| Global | `https://api.minimax.io/v1` | `https://api.minimax.io/anthropic` |
| China | `https://api.minimaxi.com/v1` | `https://api.minimaxi.com/anthropic` |

For the Anthropic-compatible API, keep `provider` set to `minimax` and pass
the base URL directly without adding `/v1`. Periscope selects its Anthropic
client for this endpoint, and the SDK appends `/v1/messages` when sending a
request:

```json
{
  "ai": {
    "provider": "minimax",
    "model": "MiniMax-M3",
    "api_key_env": "MINIMAX_API_KEY",
    "base_url": "https://api.minimax.io/anthropic",
    "throttle_sec": 0
  }
}
```

**Aliyun DashScope** (OpenAI-compatible):

```json
{
  "ai": {
    "provider": "ali",
    "model": "qwen-plus",
    "api_key_env": "DASHSCOPE_API_KEY",
    "throttle_sec": 0
  }
}
```

Use the [DashScope compatible-mode](https://help.aliyun.com/zh/dashscope/developer-reference/use-dashscope-by-calling-openai-api) endpoint. Set `DASHSCOPE_API_KEY` in your `.env`. Optional: set `base_url` to override the default `https://dashscope.aliyuncs.com/compatible-mode/v1`.

**Ollama**:

```json
{
  "ai": {
    "provider": "ollama",
    "model": "llama3.1",
    "api_key_env": "",
    "base_url": "http://192.168.1.10:11434",
    "throttle_sec": 0
  }
}
```

Omit `base_url` to use the default `http://localhost:11434/v1`.
For remote Ollama servers, set `ai.base_url` in the active config file or set
`PERISCOPE_OLLAMA_BASE_URL` in `.env`. `OLLAMA_BASE_URL` and `OLLAMA_HOST` are
also recognized. If the value omits `/v1`, Periscope appends it automatically
for Ollama's OpenAI-compatible endpoint.

### AI throttling

If your model has a strict per-minute request cap, you can slow the scorer down in the active config file:

```json
{
  "ai": {
    "throttle_sec": 4.5
  }
}
```

- `throttle_sec`: Pause between scored items in seconds. Default is `0`.
- `4.5` is a reasonable starting point for free-tier models capped around 15 requests per minute.
- Set it back to `0` if you have enough throughput headroom and want maximum speed.

### AI Concurrency

By default, AI scoring and enrichment run one item at a time. If your API endpoint supports concurrent requests, you can increase throughput:

```json
{
  "ai": {
    "analysis_concurrency": 4,
    "enrichment_concurrency": 2
  }
}
```

- `analysis_concurrency`: Number of items scored in parallel. Default is `1`.
- `enrichment_concurrency`: Number of high-scoring items enriched in parallel. Default is `1`.
- Both values are clamped to a minimum of `1`.
- Preserve the existing retry behavior per item.
- Result ordering is preserved regardless of concurrency.
- If you also use `throttle_sec`, each concurrent task sleeps independently after finishing an item.

**Custom Base URL** (for proxies):

```json
{
  "ai": {
    "provider": "anthropic",
    "base_url": "https://your-proxy.com/v1",
    ...
  }
}
```

For OpenAI-compatible gateways, Periscope sends `temperature` by default. If a newer reasoning-style model rejects that parameter with an error such as `temperature is deprecated for this model`, Periscope retries once without it and remembers that capability for later requests.

## Information Sources

All sources are configured under the top-level `sources` key in `config.json`.
Source entries also accept `profile`:

| Value | Behavior |
| --- | --- |
| `"tech-blog"` | Use that profile directly, without an AI matching call |
| `"auto"` or omitted | Let AI choose one of all loaded profiles |
| `["tech-news", "finance-news"]` | Let AI choose one profile from this candidate list |

An unknown profile ID is an error. For nested sources, set the field on the
item-producing entry, such as an RSS feed, Reddit subreddit or user, Telegram
channel, or OpenBB watchlist. See [Source Routing](profiles.md#source-routing)
for validation and fallback rules.

### GitHub

```json
{
  "sources": {
    "github": [
      {
        "type": "user_events",
        "username": "gvanrossum",
        "enabled": true,
        "category": "oss",
        "profile": "tech-news"
      },
      {
        "type": "repo_releases",
        "owner": "python",
        "repo": "cpython",
        "enabled": true,
        "category": "oss"
      }
    ]
  }
}
```

### Hacker News

```json
{
  "sources": {
    "hackernews": {
      "enabled": true,
      "fetch_top_stories": 30,
      "min_score": 100,
      "category": "tech"
    }
  }
}
```

### RSS Feeds

```json
{
  "sources": {
    "rss": [
      {
        "name": "Blog Name",
        "url": "https://example.com/feed.xml",
        "enabled": true,
        "category": "ai-ml",
        "profile": "auto"
      }
    ]
  }
}
```

### Reddit

Reddit scraping is free and does not require API keys. Subreddit posts and comments prefer `old.reddit.com`; JSON and RSS endpoints are used as fallbacks when needed.

```json
{
  "sources": {
    "reddit": {
      "enabled": true,
      "fetch_comments": 5,
      "subreddits": [
        {
          "subreddit": "MachineLearning",
          "sort": "hot",
          "fetch_limit": 25,
          "min_score": 10,
          "category": "ai-ml"
        }
      ],
      "users": [
        {
          "username": "spez",
          "sort": "new",
          "fetch_limit": 10,
          "category": "social"
        }
      ]
    }
  }
}
```

### Telegram

Telegram scraping uses the public web preview at `https://t.me/s/<channel>`, so no API key is required. Only public channels are supported.

```json
{
  "sources": {
    "telegram": {
      "enabled": true,
      "channels": [
        {
          "channel": "zaihuapd",
          "enabled": true,
          "fetch_limit": 20,
          "category": "ai-news"
        }
      ]
    }
  }
}
```

- `enabled` — enable or disable Telegram fetching globally
- `channels` — list of public Telegram channels to monitor
- `channel` — Telegram channel username only, without `@` or the full `https://t.me/` URL
- `fetch_limit` — maximum number of recent messages to inspect per channel per run (default: `20`)
- `category` — optional tag for balanced digest grouping (e.g., `"ai-news"`, `"finance"`)

### Twitter

Requires an [Apify](https://apify.com) account. Set `APIFY_TOKEN` in your `.env` file. The free tier includes $5/month of credit, enough for roughly 20,000 tweets.

```json
{
  "sources": {
    "twitter": {
      "enabled": true,
      "users": ["karpathy", "ylecun"],
      "keywords": ["LLM", "open source"],
      "fetch_limit": 10,
      "category": "social",
      "fetch_reply_text": false,
      "max_replies_per_tweet": 3,
      "max_tweets_to_expand": 10,
      "reply_min_likes": 5
    }
  }
}
```

- `users` — Twitter screen names to monitor, without the `@` prefix
- `keywords` — independent X search queries fetched via Apify scweet `source_mode: "search"`. These search beyond the configured `users`; they do not filter those users' timelines. Playwright mode logs a warning and skips keyword fetching.
- `fetch_limit` — in Apify mode, the requested tweet limit per actor run is `max(100, fetch_limit)`. All configured users share one profile run, and each non-empty keyword query starts a separate search run. This is not a total limit for the Twitter source.
- `category` — optional tag for balanced digest grouping (applies to all tweets from this source)
- `fetch_reply_text` — when `true`, fetch actual reply bodies for important tweets and append them as `community` sections, so the AI digest can factor in community discussion while claim extraction and the independent-source count still see only the author's own text. Disabled by default.
- `max_replies_per_tweet` — maximum reply lines to append per tweet (default: 3)
- `max_tweets_to_expand` — cap on how many tweets get reply expansion per run, to control Apify credit usage (default: 10)
- `reply_min_likes` — only include replies with at least this many likes (default: 0)

You can configure users, keywords, or both. Results are filtered to the current time window and merged, with duplicate tweet IDs removed across timelines and searches.

For example, the configuration above starts three discovery runs: one for both users and one for each of the two keywords. Each run requests up to 100 tweets, for up to 300 before time filtering and deduplication. Adding keyword queries increases Apify usage; optional reply expansion starts additional runs.

The scraper uses the `altimis/scweet` actor by default. You can override it with `actor_id` if needed.

### OpenBB Financial News

OpenBB is useful when you want equity or macro news from providers such as yfinance, Benzinga, FMP, Intrinio, Tiingo, SEC, or Federal Reserve through one SDK.

Install the optional dependency before enabling the source:

```bash
uv sync --extra openbb
```

If your platform struggles to build transitive dependencies, prefer:

```bash
uv pip install --only-binary=:all: openbb openbb-benzinga
```

```json
{
  "sources": {
    "openbb": {
      "enabled": true,
      "watchlists": [
        {
          "name": "megacaps",
          "enabled": true,
          "provider": "yfinance",
          "fetch_limit": 20,
          "category": "equities",
          "symbols": ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA"]
        }
      ]
    }
  }
}
```

- `enabled` — enable or disable the OpenBB source globally
- `watchlists` — list of named ticker groups; each watchlist becomes one `news.company()` call per run
- `name` — label shown in Periscope metadata and selection breakdowns
- `provider` — OpenBB provider name such as `yfinance` or `benzinga`
- `fetch_limit` — maximum news rows requested for that watchlist
- `category` — optional tag stored on fetched items
- `symbols` — ticker symbols to fetch together; group symbols by provider to keep requests efficient

OpenBB provider credentials are handled by the OpenBB SDK itself, using its own environment variables or user settings. Periscope does not pass those secrets through the active config file.

### OSS Insight (Trending GitHub Repos)

Pulls top star-gain repositories from the [OSS Insight](https://ossinsight.io) public API, which aggregates GitHub WatchEvents. Useful for surfacing repos that are gaining stars right now without needing to scrape GitHub Trending or query BigQuery.

```json
{
  "sources": {
    "ossinsight": {
      "enabled": true,
      "period": "past_24_hours",
      "languages": ["All", "Python", "TypeScript"],
      "keywords": [],
      "min_stars": 10,
      "max_items": 30,
      "category": "oss-trending"
    }
  }
}
```

- `period` — time window for star-gain ranking. Supported: `past_24_hours`, `past_28_days`. (`past_7_days` is currently broken upstream.)
- `languages` — primary language buckets to query. Use `"All"` for the full ranking, or any GitHub language label such as `"Python"`, `"TypeScript"`, `"Rust"`, `"Jupyter Notebook"`. The scraper fans out one request per language and merges results.
- `keywords` — optional case-insensitive substrings matched against `description`, `collection_names`, and `repo_name`. Only repos containing at least one keyword pass through. Leave empty to ingest everything trending.
- `min_stars` — drop repos with fewer than this many stars gained in the period.
- `max_items` — final cap after merging and sorting by `stars_gained` descending.
- `category` — optional tag for balanced digest grouping (e.g., `"oss-trending"`)

No API key is required.

### YouTube (Channel Uploads)

Ingests a channel's own public **atom feed** — the same endpoint the YouTube Data API documents:

```json
{
  "sources": {
    "youtube": {
      "enabled": true,
      "channels": [
        { "name": "3Blue1Brown", "channel_id": "UCYO_jab_esuFRV4b17AJtAw" }
      ],
      "max_videos": 15
    }
  }
}
```

- `channel_id` — the `UC...` id. On the channel page, use *View page source* and search for `"channelId"`, or read it from any video URL's `/channel/UC...` segment.
- `feed_url` — optional override for a feed served from another host.
- `max_videos` — cap per channel per run.
- `enabled` — off by default; the feed host is blocked on some networks.

One GET per channel per run, no key, no signing, no page scraping. Each item carries the video title, link, publish time, author, view count, and the **description as its text body** — that description is what the corpus indexes and claim extraction reads, which is how streaming media becomes searchable evidence. Subtitle/transcript fetching is deliberately not implemented: unauthenticated caption access relies on undocumented endpoints, and Periscope only uses official surfaces.

### Bilibili, V2EX, and Discourse

Chinese-community sources, all key-less and covered by tests:

```json
{
  "sources": {
    "bilibili": { "enabled": true, "max_videos": 15, "min_views": 1000,
                  "fetch_comments": 6, "transcript_chars": 2000 },
    "v2ex": { "enabled": true, "base_url": "https://global.v2ex.co",
              "nodes": ["programmer", "share"], "fetch_hot": true, "fetch_replies": 8 },
    "discourse": { "enabled": true, "max_topics_per_site": 8, "fetch_replies": 4,
                   "sites": [{ "base_url": "https://users.rust-lang.org", "name": "Rust Users" }] }
  }
}
```

- **Bilibili** — popular-video list plus top comments (评论区) and, where the platform exposes a documented subtitle track, a transcript excerpt. AI-generated subtitle tracks are skipped because they require a logged-in session.
- **V2EX** — node topics and the hot list via the official API, replies inlined as discussion. `base_url` may point at a reachable mirror.
- **Discourse** — the open-source forum engine behind thousands of communities: any number of `sites`, optionally narrowed by `tags` or `category`, latest topics with follow-up posts appended.

## Evidence Layer (this fork)

Everything above is upstream's daily-digest pipeline. These four blocks are what this fork adds on top: a corpus that remembers, a claim layer that checks, a research loop that iterates, and the retrieval policy that decides what counts as evidence.

Note the strictness split, because it is easy to get wrong: `Section` and `ContentItem` (the tiering primitives) and the upstream blocks `processing` / `display` / `collection` / `digest` / the root `Config` are `extra="forbid"` — a typo there fails at load. The four evidence blocks below are **not** forbid, so a misspelled key inside them is silently ignored and the default is used instead. If a knob below seems to have no effect, check the spelling first.

```json
{
  "corpus":    { "enabled": true, "path": "corpus.db",
                 "cluster_max_distance": 3, "cluster_lookback_rows": 500 },
  "analysis":  { "enabled": true, "max_claims_per_item": 5, "evidence_per_claim": 6,
                 "grade_min_sources": 2, "triage_min_trust": 0.0, "grade_budget_per_run": 8,
                 "extract_top_items": 12, "item_content_chars": 3500, "claimable_only": true },
  "research":  { "enabled": true, "evidence_per_question": 8, "max_evidence_chars": 700,
                 "planner_budget_per_invocation": 12, "claimable_only": true,
                 "max_retrieval_rounds": 3, "min_evidence_for_answer": 3, "report_template": "auto" },
  "retrieval": { "query_expansion": true, "expansion_max_terms": 4, "semantic": false,
                 "embedding_model": "", "embedding_base_url": "", "embedding_api_key_env": "",
                 "semantic_top_k": 30, "index_batch_size": 16, "on_demand_collection": false }
}
```

### `corpus`

| Key | Default | What it does |
|---|---|---|
| `enabled` | `true` | Store every collected item into SQLite. Off means the fork behaves like stateless upstream Periscope. |
| `path` | `"corpus.db"` | Database file, relative to `--data-dir`. Shared by CLI, web panel and MCP. |
| `cluster_max_distance` | `3` | SimHash Hamming cutoff for near-duplicate clustering; ≤3 is effectively the same text. This is the collapse that stops a recycled post from being counted twice. |
| `cluster_lookback_rows` | `500` | Rows re-grouped per run — clusters are recomputed, not append-only. |

Schema is versioned (`SCHEMA_VERSION = 4`) and migrations are idempotent `ALTER` + backfill: v2 added `items.claimable` + `claim_fts`, v3 added `locator` / `time_basis` / `sections_json`, v4 added `publisher` / `trust` / `trust_features_json`. An old database upgrades on open; backfilled tiers are recorded as `provenance="legacy_marker"` and discounted, so inferred history never claims the same confidence as declared history.

### `analysis`

| Key | Default | What it does |
|---|---|---|
| `enabled` | `true` | Turn claim extraction, evidence linking and grading on. Off leaves the corpus as pure searchable memory. |
| `max_claims_per_item` | `5` | Cap on atomic claims distilled from one item. |
| `evidence_per_claim` | `6` | Cap on linked evidence rows per claim, enforced where the rows are written. Readers no longer set their own ceilings, so the grader's prompt, `ps_get_claim`, the panel and `eval_claims.py --export` all show the same set — three different caps used to live there (6 / 8 / 6), which meant a human labelled a different excerpt set than the model was shown. |
| `grade_min_sources` | `2` | **Triage floor, not a verdict.** Below it a claim is never graded — which is why reports now list un-graded claims with a reason instead of dropping them. |
| `triage_min_trust` | `0.0` | Second triage gate: only claims with aggregated `T ≥` this value get an LLM call. **`0.0` means the gate is off**, preserving pre-P1 behaviour; the threshold is a hand-set prior, not a fitted value (see `docs/evaluation.md`). |
| `supported_min_trust` | `null` | T cut point for the `supported` gate. `null` keeps the code's hand prior (`0.55`). This is where a θ from `scripts/eval_claims.py --score` lands — **and until the human labels exist, no such fitted value exists**, so leaving it `null` is the honest setting. |
| 拟合出的 `triage` 该放哪 | — | 放上面的 `triage_min_trust`。`Thresholds.triage` 在运行期**没有读取点**（只有 `roc_thresholds()` 产出它、报告打印它），所以不为它开第二个配置字段 —— 一个没人读的把手比没有把手更坏。 |
| `same_family_prior` | `null` | Source prior a single-family claim must reach for depth to substitute for breadth (hand prior `0.40`). |
| `same_family_publishers` | `null` | Distinct publishers within one family that count as deep corroboration (hand prior `3`). |

These three are not cosmetic: `grade_claim` runs the gates against the stored votes, so setting them changes verdicts on the product path. When the gate vetoes a model's `supported`, the claim is stored as `unsupported` with `verdict_source='trust_gate'` and the report says 🚫 未通过可信度门（模型原判 supported） rather than pretending the model changed its mind. `ps_validate_config` 还会对着 `data/eval/claims_results.json` 回一句：如果标注已经拟出阈值而配置仍是旧值，它会说"拟合值没被用上"。
| `grade_budget_per_run` | `8` | LLM calls reserved for grading per run, on a rate-limited free tier. |
| `extract_top_items` | `12` | Analyse at most this many *new* items per run — the widening loop re-fetches `time_basis="unknown"` items every cycle, and dedup only stops duplicate rows, not duplicate spend. |
| `item_content_chars` | `3500` | Truncation for the extraction prompt. |
| `claimable_only` | `true` | Claims may only come from author-written text. Turn off for the ablation arm-A comparison. |

### `research`

| Key | Default | What it does |
|---|---|---|
| `enabled` | `true` | Allow research sessions at all (CLI, panel and MCP all check it). |
| `evidence_per_question` | `8` | Evidence rows fetched per sub-question. |
| `max_evidence_chars` | `700` | Per-item excerpt budget. |
| `planner_budget_per_invocation` | `12` | LLM calls available to the decomposition/answering loop before it falls back to deterministic behaviour. |
| `claimable_only` | `true` | Crowd text is a lead, never evidence, in the retrieval the session does. |
| `max_retrieval_rounds` | `3` | Widening steps per sub-question (`baseline → widen_terms → switch_source_family → rewrite_query → collect_keywords`). |
| `min_evidence_for_answer` | `3` | Below this the loop keeps widening instead of answering. |
| `report_template` | `"auto"` | Report skeleton: `auto` infers 背景调查 / 市场调研 / 方法探索 from the question, `flat` disables it. Timeline, disagreements and open questions are computed from stored data, never from the model. |

### `retrieval`

The lexical leg (FTS5 trigram BM25) is always on and free; everything below is a choice about spending.

| Key | Default | What it does |
|---|---|---|
| `query_expansion` | `true` | Ask the model for the word forms the corpus would use (cross-lingual, aliases, entities, numbers). Costs one cached LLM call per sub-question, so repeating a question does not repeat the spend. |
| `expansion_max_terms` | `4` | Cap on generated terms per query. |
| `semantic` | `false` | Enable the vector leg. Off unless a model name is given: many hubs do not serve `/embeddings`, and a silent fallback beats an error every round. |
| `embedding_model` | `""` | Model key the vector index is partitioned by — switching models does not mix vectors. |
| `embedding_base_url` | `""` | OpenAI-compatible endpoint for embeddings; empty falls back to the configured AI provider. |
| `embedding_api_key_env` | `""` | Name of the environment variable holding that endpoint's key. |
| `semantic_top_k` | `30` | Depth fused into the lexical result list via RRF (BM25 scores and cosines are not comparable; ranks are). |
| `index_batch_size` | `16` | Items embedded per request. |
| `on_demand_collection` | `false` | Let a stuck sub-question trigger one live collection pass (GDELT / Google News) into the corpus. Off by default: it reaches the network mid-session, so it must be a choice. |

Indexing happens inside `investigate()`, never in the daily pipeline — nobody should pay for vectors on a question no one asked. Full mechanism and measurements: [docs/retrieval.md](retrieval.md), [docs/evaluation.md](evaluation.md).

## Filtering

Score filtering is configured under `processing.profile_settings` in the runtime
configuration. Each profile can use a different `threshold`; set it to `null` or
omit that profile's settings to disable score filtering. See [Processing
Profiles](profiles.md#filtering) and [Scoring](scoring.md).

The runtime `collection` section controls the fetch window and contains only
`time_window_hours`:

```json
{
  "collection": {
    "time_window_hours": 24
  }
}
```

- `time_window_hours`: Fetch content from last N hours

The runtime `digest` section controls final section order and optional balanced
digest limits:

```json
{
  "digest": {
    "max_items": 20,
    "profile_order": ["tech-news", "tech-blog", "finance-news"],
    "category_groups": {
      "ai": {
        "name": "AI / Machine Learning",
        "limit": 5,
        "categories": ["ai-news", "ai-tools", "machine-learning", "llm"]
      },
      "finance": {
        "name": "Finance",
        "limit": 5,
        "categories": ["finance", "equities", "crypto"]
      }
    },
    "default_group": "other",
    "default_group_limit": 3
  }
}
```

- `max_items`: Optional final cap after all group limits are applied
- `profile_order`: Optional final-summary section priority. When non-empty,
  loaded profiles not listed here are appended in profile discovery order.
  When empty or omitted, sections follow their first appearance in the selected
  items. Unknown or duplicate IDs are rejected. The example prioritizes the
  three listed profiles in that order.
- `category_groups`: Optional map of quota groups. Each group requires a positive
  `limit` and a non-empty `categories` list. Items within each group are kept by
  analysis score, highest first.
- `category_groups.*.name`: Optional display name used in run logs
- `default_group`: Group key for items whose category does not match any
  configured group. Default is `other`.
- `default_group_limit`: Optional positive limit for unmatched items. If omitted,
  unmatched items are unlimited except for `max_items`.

Balanced digest filtering runs after configured profile filtering and topic
deduplication, but before enrichment. This reduces enrichment calls to only the
items that can appear in the final digest.

Group matching uses the source category stored in `ContentItem.metadata.category`.
All source types support a `category` field: `sources.rss[].category`,
`sources.github[].category`, `sources.hackernews.category`,
`sources.reddit.subreddits[].category`, `sources.reddit.users[].category`,
`sources.telegram.channels[].category`, `sources.twitter.category`,
`sources.openbb.watchlists[].category`, `sources.ossinsight.category`,
`sources.gdelt.category`, and `sources.google_news.category`.
Sources without a category set enter the default group.

If the same category appears in multiple groups, Periscope logs a warning and uses
the first group in configuration order. Omitting both `category_groups` and
`max_items` disables balanced digest limits; configured profile thresholds still
apply.

## Environment Variable Substitution

Any string value in the active config file supports `${VAR_NAME}` syntax. Variables are expanded at runtime from the environment (including values loaded from `.env`). This lets you keep secrets, tenant-specific endpoints, and private URLs out of the checked-in JSON file.

Example:

```json
{
  "ai": {
    "base_url": "${PERISCOPE_AI_BASE_URL}"
  },
  "sources": {
    "rss": [
      {
        "name": "LWN.net",
        "url": "https://lwn.net/headlines/full_text?key=${LWN_KEY}",
        "enabled": true
      }
    ]
  },
  "webhook": {
    "url_env": "PERISCOPE_WEBHOOK_URL",
    "headers": "Authorization: Bearer ${PERISCOPE_WEBHOOK_TOKEN}"
  }
}
```

- `${NAME}` is replaced only when `NAME` is a valid identifier like `LWN_KEY` or `PERISCOPE_AI_BASE_URL`.
- Unset variables are left as `${NAME}` instead of becoming an empty string, so configuration mistakes fail loudly downstream.
- Expansion is recursive through dicts, lists, and tuples; non-string values are left unchanged.

## Process Environment Variables

Besides the names you reference with `${...}` inside the config, the programs read four
variables directly. They were previously undocumented even though one of them is named in
an error message the MCP server prints — i.e. the software tells you to set a variable no
guide mentioned.

| Variable | Read by | Effect |
|---|---|---|
| `PERISCOPE_PATH` | `src/mcp/pipeline_adapter.py` | Where the repository lives, used to locate the config and corpus when `periscope_path` is not passed to the tool. The MCP error `Periscope repository was not found. Pass periscope_path or set PERISCOPE_PATH.` refers to this. |
| `PERISCOPE_DATA_DIR` | `periscope/runtime/paths.py` | Where the corpus and topic run records live. The single switch for moving the database off the checkout; unset, it stays inside the scratch directory. `periscope-topic`, `periscope` and the maintenance modules all honour it. |
| `PERISCOPE_COOKIE_DIR` | `periscope/runtime/paths.py` | Where platform session cookies are written. Worth setting on a read-only mount or a shared checkout: a real account's session does not belong in the repository. |
| `PERISCOPE_BROWSER_PROFILE_DIR` | `periscope/runtime/paths.py` | Persistent Chromium profiles for the platforms that need a signed-in session (小红书 / 知乎 / 贴吧). Same class of secret as the cookies above, only larger. |
| `PERISCOPE_COLLECT_DIR` | `periscope/runtime/paths.py` | Where raw collection output goes, defaulting to `<scratch>/collect`. `periscope.operations.ingest` reads it first and still tolerates the historical root-level files. |
| `PERISCOPE_REPORT_DIR` | `periscope/runtime/paths.py` | Where probe logs and diagnostic reports are written, defaulting to `<scratch>/reports`. |
| `PERISCOPE_MCP_SECRETS_PATH` | `src/mcp/pipeline_adapter.py` | Explicit path to the MCP secrets file. If it is set but the file is missing, the server fails with `PS_SECRETS_NOT_FOUND` rather than silently falling back. |
| `PERISCOPE_SCRATCH_DIR` | `src/_scratch.py` | Where the evaluation harnesses and the test suite put throwaway files. Unset by default, in which case the repository-local `.periscope-scratch/` is used and the system temp folder is only a last resort. See [Scratch directories](#scratch-directories). |

The MCP server is the one entry point that resolves its corpus from the config file
next to `periscope_path` (`<periscope>/data/config.json` by default) rather than from
`PERISCOPE_DATA_DIR`. To point it at another corpus, pass `periscope_path`/`config_path`
to the tool or set `PERISCOPE_PATH`; setting `PERISCOPE_DATA_DIR` alone will not move
what `ps_corpus_stats` reads.

## Scratch directories

The retrieval/multi-turn harnesses and the test suite need a writable directory for
throwaway databases. `src/_scratch.py` decides where that is, and the rule is worth
knowing because the obvious answer — "whatever the OS calls a temp folder" — is the one
that breaks.

Candidates are tried in order, and a candidate only counts once a probe file has been
written **and** the directory listed (existence is not enough — see below):

1. `PERISCOPE_SCRATCH_DIR`, if set;
2. `.periscope-scratch/` inside the checkout;
3. the system temp folder.

The checkout comes before the system temp folder for a concrete reason: a run has already
read its own source out of that tree, so it is the one location proven writable, whereas
the temp folder is an untested assumption.

**Why not just use `tempfile`.** Some confined runners hand a process a temp directory it
cannot use at all: the directory is created, and then every read, write and
`sqlite3.connect` inside it is refused. Nothing degrades gracefully there, because
`TemporaryDirectory.__exit__` raises on cleanup — so a harness that did all its work
correctly still exits non-zero and prints a traceback instead of its table. If no
candidate is usable, `scratch_root()` raises `ScratchUnavailable` naming every path it
tried and the reason each failed, rather than letting the error surface three frames down
as `unable to open database file`.

**`PERISCOPE_SCRATCH_DIR` is read as a constant, not a literal**, so the
env-var guard test does not discover it automatically; this table is what keeps it
documented.

One limit worth stating: the test suite's own `scratch_path` fixture uses this helper, but
pytest's built-in `tmp_path` still cannot be rescued by it in such an environment, because
pytest provisions each test directory with `mkdir(mode=0o700)` and strips group/other bits
from the base folder (`_pytest/tmpdir.py`). New tests should use `scratch_path`.

## Email Subscription

Email delivery is optional and disabled unless `email.enabled` is `true`. Periscope uses SMTP to send daily summaries and IMAP to check subscribe/unsubscribe requests.

```json
{
  "email": {
    "enabled": true,
    "smtp_server": "smtp.qq.com",
    "smtp_port": 465,
    "smtp_username": null,
    "imap_enabled": true,
    "imap_server": "imap.qq.com",
    "imap_port": 993,
    "email_address": "xxx@qq.com",
    "password_env": "EMAIL_PASSWORD",
    "sender_name": "Periscope Daily",
    "subscribe_keyword": "SUBSCRIBE",
    "unsubscribe_keyword": "UNSUBSCRIBE"
  }
}
```

- `enabled`: Turns email subscription handling and daily email delivery on or off.
- `smtp_server` / `smtp_port`: SMTP server used to send emails.
- `smtp_username`: Optional SMTP login username. If omitted, Periscope uses `email_address`.
- `imap_enabled`: Turns IMAP subscribe/unsubscribe checks on or off. Set it to `false` for send-only SMTP providers.
- `imap_server` / `imap_port`: IMAP server used to scan incoming subscription requests when `imap_enabled` is `true`.
- `email_address`: Sender account and mailbox checked for subscription requests.
- `password_env`: Environment variable containing the email password or app password. Defaults to `EMAIL_PASSWORD`.
- `sender_name`: Display name shown in sent emails.
- `subscribe_keyword` / `unsubscribe_keyword`: Keywords Periscope looks for in incoming email subjects.

Resend SMTP example:

```json
{
  "email": {
    "enabled": true,
    "smtp_server": "smtp.resend.com",
    "smtp_port": 465,
    "smtp_username": "resend",
    "password_env": "RESEND_API_KEY",
    "imap_enabled": false,
    "imap_server": "",
    "imap_port": 993,
    "email_address": "noreply@example.com",
    "sender_name": "Periscope Daily"
  }
}
```

Set `RESEND_API_KEY` in `.env`. Recipients are loaded from `<data-dir>/subscribers.json` (`data/subscribers.json` by default).

## Webhook Notification

Webhook notification is optional and disabled unless `webhook.enabled` is `true`. Periscope can call Feishu/Lark, DingTalk, Slack, Discord, or any custom webhook endpoint when the pipeline succeeds or fails.

```json
{
  "webhook": {
    "enabled": true,
    "url_env": "PERISCOPE_WEBHOOK_URL",
    "delivery": "summary",
    "overview_position": "first",
    "platform": "generic",
    "layout": "markdown",
    "fallback_layout": "markdown",
    "languages": null,
    "request_body": {
      "text": "#{message_title}\n#{summary}"
    },
    "headers": ""
  }
}
```

- `enabled`: Turns webhook delivery on or off. The default is `false`.
- `url_env`: Environment variable that contains the webhook URL. For example, set `PERISCOPE_WEBHOOK_URL=https://...` in `.env`.
- `delivery`: Controls how messages are sent. Use `summary` for one full message, or `summary_and_items` for one overview message followed by one message per selected item.
- `overview_position`: Controls where the overview is sent in `summary_and_items` mode. Use `first` for the traditional order, or `last` to send item details in reverse and keep the overview as the newest chat message.
- `platform`: Optional webhook platform hint. Use `generic` by default, or `feishu` / `lark` to enable platform-specific card rendering.
- `layout`: Controls the message layout. Use `markdown` for templated Markdown delivery, or `collapsible` with `platform: "feishu"` / `"lark"` for a single Feishu Card JSON 2.0 message with each item in a collapsed panel.
- `fallback_layout`: Reserved fallback layout for unsupported platform/layout combinations. The current safe fallback is `markdown`.
- `languages`: Optional webhook-only language filter. Use `["zh"]` or `["en"]` to send only selected languages; use `null` or omit it to send all configured `ai.languages`.
- `request_body`: Optional request body. If empty, Periscope sends a `GET` request. If provided, Periscope sends a `POST` request.
- `headers`: Optional custom headers, one `Key: Value` pair per line.

When `request_body` is a JSON object or array, Periscope renders placeholders and serializes it as JSON. When it is a string, Periscope renders it directly and detects JSON if the rendered string is valid JSON.

### Delivery Modes And Layouts

`delivery` controls how many webhook messages Periscope sends:

- `summary`: Sends one message containing the full daily summary. This is simple, but some chat platforms may reject long messages.
- `summary_and_items`: Sends one overview message plus one message per selected item. In each item message, `#{summary}` contains only that item's Markdown body. This is useful for platforms that reject or truncate long messages.

`layout` controls how each message is rendered:

- `markdown`: Uses your `request_body` template for each message. This is the default and works with generic webhooks, DingTalk, Slack, Discord, Feishu, and Lark.
- `collapsible`: Currently supported for `platform: "feishu"` or `"lark"`. Periscope ignores `request_body` and builds one Feishu/Lark Card JSON 2.0 message with each item in a collapsed panel.

For platforms without a platform-specific layout, keep `layout: "markdown"` and choose the message count with `delivery`.

Example `summary_and_items` Markdown delivery config:

```json
{
  "webhook": {
    "enabled": true,
    "url_env": "PERISCOPE_WEBHOOK_URL",
    "delivery": "summary_and_items",
    "overview_position": "last",
    "platform": "generic",
    "layout": "markdown",
    "request_body": {
      "text": "#{message_title}\n\n#{summary?limit=3000&split=---}"
    }
  }
}
```

With `summary_and_items`, Periscope sends one overview plus one message per selected item. `overview_position: "last"` sends item messages first and keeps the overview as the newest chat message; omit it or set `"first"` to send the overview first.

### Webhook Templates

Available variables:

| Variable | Description |
|----------|-------------|
| `#{date}` | Report date, for example `2026-04-24` |
| `#{language}` | Language code, such as `en` or `zh` |
| `#{important_items}` | Number of items selected by profile filtering |
| `#{all_items}` | Total number of fetched items |
| `#{result}` | `success` or `failed` |
| `#{timestamp}` | Unix timestamp |
| `#{message_title}` | Message title, such as the daily title, overview title, or item title |
| `#{message_kind}` | Message kind: `summary`, `overview`, `item`, `failure`, or `manual` |
| `#{summary}` | Message Markdown. In `summary_and_items` mode this is the overview or one item body, depending on the message |

When `delivery` is `summary_and_items`, item messages also include:

| Variable | Description |
|----------|-------------|
| `#{item_index}` | 1-based item number |
| `#{item_count}` | Total number of item messages |
| `#{profile_item_index}` | 1-based item number within the current Profile |
| `#{profile_item_count}` | Number of item messages in the current Profile |
| `#{item_profile}` | Current Profile ID |
| `#{item_profile_name}` | Localized current Profile name |
| `#{item_title}` | Current item title |
| `#{item_url}` | Current item URL |
| `#{item_score}` | Current item analysis score |

For webhook delivery, Periscope flattens HTML disclosure blocks such as `<details><summary>...</summary>` in `#{summary}` into plain Markdown link lists. This makes the generated summary easier to render in chat products. Saved Markdown files, GitHub Pages, and email content are unchanged.

Use `#{key?limit=N&split=DELIM}` to truncate long values by splitting on `DELIM` and keeping segments until the total character count reaches `N`.

```text
#{summary?limit=3000&split=---}
```

### DingTalk

In DingTalk, create a custom group robot and use a custom keyword such as `Periscope`. The keyword must appear in the body content.

```json
{
  "msgtype": "markdown",
  "markdown": {
    "title": "Periscope #{date} Daily",
    "text": "Periscope result: #{result}\n\nPeriscope important items: #{important_items}/#{all_items}\n\n#{summary}"
  }
}
```

### Feishu / Lark

In Feishu or Lark, create a custom group robot and use a custom keyword such as `Periscope`. The keyword must appear in the body content.

Use Card JSON 2.0 for Markdown rendering. The card must include `"schema": "2.0"` and put rich-text Markdown components under `card.body.elements`.

To keep the group chat compact while still allowing readers to browse the full briefing inside Feishu, use the collapsible layout:

```json
{
  "webhook": {
    "enabled": true,
    "url_env": "PERISCOPE_WEBHOOK_URL",
    "platform": "feishu",
    "layout": "collapsible",
    "fallback_layout": "markdown",
    "languages": ["zh"]
  }
}
```

With this layout, Periscope sends one interactive card containing the overview and one collapsed panel per selected item. Each panel can be expanded in Feishu to read the full item detail. The regular `request_body` template is ignored for this rendered card.

```json
{
  "msg_type": "interactive",
  "card": {
    "schema": "2.0",
    "config": {
      "wide_screen_mode": true
    },
    "header": {
      "title": {
        "tag": "plain_text",
        "content": "#{message_title}"
      },
      "template": "blue"
    },
    "body": {
      "elements": [
        {
          "tag": "markdown",
          "content": "Periscope result: #{result}\nPeriscope important items: #{important_items}/#{all_items}"
        },
        {
          "tag": "hr"
        },
        {
          "tag": "markdown",
          "content": "#{summary}"
        }
      ]
    }
  }
}
```

### Testing

Use `periscope-webhook` to preview or send a test notification without running the full pipeline:

```bash
uv run periscope-webhook --dry-run
```

| Option | Default | Description |
|--------|---------|-------------|
| `--lang LANG` | first configured language | Language to test |
| `--dry-run` | off | Preview rendered content without sending |
| `--delivery {summary,summary_and_items}` | value from config | Override delivery mode for this test |
| `-d`, `--data-dir PATH` | `data` | Path to the data directory |
| `-c`, `--config PATH` | `<data-dir>/config.json` | Path to config file |
| `-l`, `--log-level LEVEL` | `WARNING` | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL) |


## WeChat Notification

Periscope sends briefings to your WeChat through the iLink Bot API, following
Tencent's `openclaw-weixin` client protocol. Enable it in your configuration:

```json
{
  "wechat": {
    "enabled": true,
    "languages": ["zh"],
    "chunk_size": 4000
  }
}
```

- `enabled`: Defaults to `false`.
- `languages`: Optional filter; omit it or use `null` to send all `ai.languages`.
- `chunk_size`: Maximum characters per message, from 1 to 4000 (default: 4000).
  Long briefings are split at paragraph or line boundaries where possible.

```bash
uv run periscope-wechat login                     # scan with WeChat, then message the bot
uv run periscope-wechat status                    # connection and estimated replies left
uv run periscope-wechat test --lang zh --dry-run  # preview without connecting or sending
uv run periscope-wechat test --lang zh             # send a test message
```

The normal `periscope` run then delivers its generated briefings and failure
notifications. Login credentials and the
latest conversation context are saved in `<data-dir>/wechat_session.json`.
Keep this file between scheduled runs; on POSIX it is written with mode `0600`.

**WeChat limits:** a user message provides the context required for replies.
Live testing of this integration observed a limit of 10 replies per context;
Periscope tracks an estimate, reminds you when it runs low, and stops on a server
rejection. Send the bot another message to refresh the context. Long or
multilingual briefings may exhaust the budget partway through. A daily budget
reset has not been confirmed; the API response remains authoritative.

If setup timed out waiting for your first message, send one and run
`uv run periscope-wechat status --refresh`. A receive-session timeout (`-14`) does
not necessarily prevent delivery; if it persists, use `login --force`.
Markdown is adapted for WeChat by flattening HTML and removing images and
in-page links.

For custom paths, put `-d` / `-c` before the subcommand, for example
`uv run periscope-wechat -d ./my-data login`. With Docker, reuse the existing data
mount and override the entrypoint:

```bash
docker compose run --rm --entrypoint uv periscope-collect run periscope-wechat login
docker compose run --rm --entrypoint uv periscope-collect run periscope-wechat test --lang zh
```

## Scheduling and Generated Files

Periscope writes generated summaries to `data/summaries/` (or `<data-dir>/summaries/` when `--data-dir` is set). The repository keeps one GitHub-syntax automation file, `.github/workflows/tests.yml`, and **it does not run on this platform: AtomGit executes no GitHub-syntax workflows** (`check_tasks_num` is 0 on every pull request, checked). `docs/` is plain Markdown in the repository, not a built site.

What works instead on `NLY22/periscope`: schedule whatever can run a shell — `cron` / `systemd timer` around `uv run periscope --hours 24`, or `docker compose run --rm periscope-collect --hours 24` — and read the results from `data/summaries/`. The workflow file is kept because it would work if this repo were mirrored to GitHub; on this platform verification is a human running the commands above.

## MCP Server

Periscope ships an MCP server for AI assistants and MCP-compatible clients: **36 tools**, covering the staged pipeline, public crawling, evidence and claims, the existing research loop, and seven investigation tools that use the running local backend. See `src/mcp/README.md` for the full tool list.

`PERISCOPE_BACKEND_URL` selects the running local HTTP backend for the new MCP investigation tools; it defaults to `http://127.0.0.1:8790` and accepts only loopback HTTP origins. Start `periscope-web` before using these tools.

```bash
uv run periscope-mcp
```

See [`src/mcp/README.md`](../src/mcp/README.md) for the full tool reference and [`src/mcp/integration.md`](../src/mcp/integration.md) for client setup.
