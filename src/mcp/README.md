# Periscope MCP

The MCP server exposes the fetch → score → digest pipeline as staged tools, public crawling, the evidence corpus and claim layer as read tools, and the research session as **per-round verbs**.

The MCP layer does not reimplement business logic. It reuses the existing fetch, score, filter, enrich, and summarize modules, and the same `corpus.db` that the CLI and the web panel share.

## Tools

| Tool | Description |
| --- | --- |
| `ps_validate_config` | Validate Periscope config and required environment variables |
| `ps_fetch_items` | Fetch and deduplicate content into the `raw` stage |
| `ps_score_items` | Score items from a stage into `scored` |
| `ps_filter_items` | Filter scored items into `filtered` |
| `ps_enrich_items` | Enrich filtered items into `enriched` |
| `ps_generate_summary` | Generate markdown from a stage |
| `ps_run_pipeline` | Run fetch -> score -> filter -> enrich -> summarize |
| `ps_list_runs` | List recent run artifacts |
| `ps_get_run_meta` | Read metadata for a run |
| `ps_get_run_stage` | Read items from a run stage |
| `ps_get_run_summary` | Read a generated summary |
| `ps_get_metrics` | Read in-memory server metrics |
| `ps_crawl_public` | Crawl explicit public URLs and optional GET form fields; return text and reports, optionally save to the configured corpus |
| `ps_evidence_get` | Read a saved public-web evidence snapshot by object and version ID |
| `ps_investigation_create` | Create an investigation in the local backend |
| `ps_investigation_list` | List investigations in the local backend |
| `ps_investigation_get` | Read an investigation and its saved rounds |
| `ps_investigation_submit` | Start a bounded crawl from public URLs, or discover public web, academic, community and browser-backed leads when URLs and the legacy `max_pages` option are omitted |
| `ps_investigation_status` | Read a round and its evidence events after a cursor |
| `ps_investigation_stop` | Stop a running round and keep saved evidence |
| `ps_investigation_evidence` | Read a saved evidence version from the same local backend |
| `ps_corpus_stats` | Evidence-corpus overview (items, clusters, claims, sessions) |
| `ps_corpus_search` | Full-text search over everything ever collected (CJK-aware) |
| `ps_corpus_recent` | Most recent corpus items, optionally one source |
| `ps_corpus_import` | Ingest a user export (`{"items": [...]}`) with declared tiers; `dry_run` previews without storing |
| `ps_list_claims` | Claims by pipeline status with verdicts, trust, `ungraded_reason` and independent-source counts |
| `ps_get_claim` | One claim with its linked evidence rows and recorded contradictions |
| `ps_research_start` | Open a long-session research task → cited report |
| `ps_research_followup` | Macro: advance the session until it finalises or has to ask |
| `ps_research_step` | One round: decide a verb, recompute only the named branches, return the delta |
| `ps_research_draft` | Read the versioned draft (revision, locked/stale sections, per-section evidence) |
| `ps_research_edit` | Edit one section — creates a `user_edit` revision and locks that section |
| `ps_research_answer` | Answer or skip a request the system raised, resuming a parked session |
| `ps_research_status` | Session state: sub-question tree, turns, widening actions, current report |
| `ps_research_list` | Recent research sessions, including `awaiting_user` ones |
| `ps_send_webhook` | Deliver a summary to the configured channel |

### The research verbs, in one round

`ps_research_step` returns a `TurnResult`: `revision`, `move` (`askuser` / `rescope` / `deepen` / `finalize`), `changed_sections`, `new_evidence`, `verdict_changes` and `pending_request`. When the move is `askuser` the session lands in `awaiting_user` and a `research_requests` row opens; `ps_research_answer` closes it (answered or skipped) and continues the same session. A section the user edited or locked is never overwritten by a later recompute — it is marked `stale` and kept. See [docs/retrieval.md](../../docs/retrieval.md) for the layering and trust rules behind those numbers.

### Importing a user export

`ps_corpus_import` is the sanctioned path for sources Periscope must not scrape — the design excludes captcha solving, request signing and account pools, so a gated platform arrives as text the user's own account can already see. It reaches no network.

```json
{
  "items": [
    {
      "source_type": "rss",
      "title": "某笔记：定价对比",
      "locator": "xhs:note:abc123",
      "author": "作者甲",
      "published_at": "2026-09-20T00:00:00+00:00",
      "metadata": {"source_label": "xiaohongshu"},
      "sections": [
        {"tier": "primary", "text": "官方定价是每百万 token 2 元。"},
        {"tier": "community", "author": "路人乙", "text": "我觉得明明是 5 元。"}
      ]
    }
  ]
}
```

Rules that matter:

- **Tiers are declared, never inferred.** `community` text from an export stays a lead: it is searchable in the full-text index but cannot enter `claimable`, claim extraction, or the independent-source count. An item with no `sections` at all is stored as one `legacy_marker` section, which the trust model already discounts.
- **Provenance defaults to `manual_export`** (factor 0.85) because Periscope did not fetch the page and cannot confirm it said this. A payload may declare `transcript` / `ocr` / `vlm` / `author` per section instead.
- **`source_type` must be one of the 14 registered families**, because it selects the credibility prior and the source family used by independence counting. Put the human name in `metadata.source_label`. An import may not invent its own prior.
- **`locator` (or `url`) is the identity**; without one the item is rejected, since re-importing the same export would otherwise create a second copy. Ids are derived from the locator, so importing the same file twice reports `items_new: 0`.
- Each item is validated independently: one bad item is returned in `rejected` with every problem it has, the rest still land.

The same file ships as [`data/export.example.json`](../../data/export.example.json), and the test suite parses it, so the example cannot drift from the implementation.

Same payload on the CLI (`uv run python scripts/import_corpus.py --file export.json --data-dir data`, plus `--dry-run` to validate without opening a database) and on the panel, which has a section for it (`POST /api/import`, answering 400 only when nothing at all could be imported). The panel's 只校验 button sends the same body with `"dry_run": true`: it runs the identical validation loop and writes nothing, so what the preview counts is what the import would accept.

**All three entries are one feature, checked as such** (`tests/test_mcp_parity.py`): each can preview (`dry_run` / `--dry-run` / 只校验), each delegates validation to `src/corpus/ingest.py` rather than re-implementing it, and `tiering` is exposed by the MCP tool and the CLI — the two places that reproduce ablation arms — and deliberately *not* by the panel, where offering `marker` would invite importing evidence under the weaker layering rule.

## Error Codes

Every tool answers `{"ok": false, "error": {"code", "message", "details"}}`.
The code is what an agent should branch on; `message` is for a human.

| Code | Meaning | What to do |
| --- | --- | --- |
| `PS_MISSING_API_KEY` | The provider named by `ai.api_key_env` has no key in the environment | Export that variable (or put it in `.env`) and call again — the run's fetched items are already stored |
| `PS_CONFIG_NOT_FOUND` | No config file at the resolved path | Pass `periscope_path` / `config_path`, or create `<data-dir>/config.json` |
| `PS_CONFIG_INVALID` | The config parsed but failed validation | Fix the named block; the message carries the pydantic error |
| `PS_STAGE_NOT_FOUND` | A stage artifact (`raw` / `scored` / …) is absent for that `run_id` | Check `ps_get_run_meta` first — scoring needs a `raw` stage to exist |
| `PS_RUN_NOT_FOUND` | No run with that id | `ps_list_runs` |
| `PS_INVALID_INPUT` | The arguments themselves were rejected | Fix the arguments; `details` names the field |
| `PS_INTERNAL_ERROR` | An unexpected failure | The message is the raw exception; this is the only code that means "a bug" |

| `PS_RUN_NOT_FOUND` | No run with that id | `ps_list_runs` |
| `PS_INVALID_STAGE` | Not a stage name the pipeline knows | `raw` / `scored` / `filtered` / `enriched` |
| `PS_NOT_FOUND` | A generic lookup miss | Read the message for which object |
| `PS_EMPTY_INPUT` | Nothing to act on (no items, no message) | Fetch or pass content first |
| `PS_FEATURE_DISABLED` | The feature is off in this config | Turn it on, or use a tool that is enabled |
| `PS_INVALID_REPO_PATH` | `periscope_path` is not a checkout | Point it at a directory containing `periscope/` |
| `PS_REPO_NOT_FOUND` | Could not locate a checkout at all | Pass `periscope_path` or set `PERISCOPE_PATH` |
| `PS_SECRETS_NOT_FOUND` | `PERISCOPE_MCP_SECRETS_PATH` is set but the file is missing | Create it, or unset the variable |
| `PS_SECRETS_INVALID` | The secrets file exists but will not parse | It must be JSON |
| `PS_BACKEND_UNAVAILABLE` | The local web backend is not running | Start `periscope-web` on the same data directory |
| `PS_CLAIM_NOT_FOUND` | No claim with that id | `ps_list_claims` |
| `PS_SESSION_NOT_FOUND` | No research session with that id | `ps_research_list` |
| `PS_SUMMARY_NOT_FOUND` | No summary for that run and language | `ps_generate_summary` |
| `PS_IMPORT_FAILED` | The import rejected every row | Read `details`; `dry_run` shows why per row |

A missing API key is the case worth calling out: it reaches the server as a
plain `ValueError` from the AI client, and it used to be reported as
`PS_INTERNAL_ERROR` with no details — telling an agent the server was broken
when the fix is one environment variable. `ps_run_pipeline` can get there after
its fetch stage has already succeeded, so the key is the only thing missing and
the collected items are not lost.

## Resources

- `periscope://server/info`
- `periscope://metrics`
- `periscope://runs`
- `periscope://runs/{run_id}/meta`
- `periscope://runs/{run_id}/items/{stage}`
- `periscope://runs/{run_id}/summary/{language}`
- `periscope://config/effective`

## Install and Start

```bash
uv sync
uv run periscope-mcp
```

| Option | Default | Description |
|--------|---------|-------------|
| `-l`, `--log-level LEVEL` | `INFO` | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL) |

The server runs over stdio and is intended to be launched by an MCP client. Stdout is reserved for the MCP protocol; progress, logs, warnings, and errors are written to stderr through one shared Rich console.

## Run Artifacts

Each run writes artifacts under `data/mcp-runs/<run_id>/`:

- `meta.json`
- `raw_items.json`
- `scored_items.json`
- `filtered_items.json`
- `enriched_items.json`
- `summary-<lang>.md`

## Design Principles

1. Keep Periscope as the single source of business logic.
2. Preserve staged re-entry so a run can continue from intermediate artifacts.
3. Default to no extra side effects unless explicitly requested.
4. Periscope evidence tools (`ps_corpus_*`, `ps_list_claims`, `ps_get_claim`, `ps_research_*`) act on the shared `corpus.db`, not the per-run artifacts — sessions and evidence survive server restarts and are visible to the CLI and web panel alike.

## Client Setup

See [integration.md](integration.md).
