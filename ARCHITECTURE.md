# Architecture

> **Status: design draft.** This document describes the target architecture. Components are built in the phases listed in the [README](README.md#roadmap). Thresholds, weights and limits marked *initial* will be revisited once the first baseline exists.

![Creator Scout architecture](docs/architecture.svg)

## Goals

Creator Scout covers the influencer marketing "micro loop": **discover** creators, **activate** a campaign, and **report** on what worked. The core question every design choice serves:

> How fast can a marketer build a creator shortlist they actually trust?

That leads to four principles:

1. **The agent proposes, the human approves, the BFF writes.** The agent never mutates state. Writes happen only through the BFF after an explicit user action.
2. **Every claim is grounded in data.** A recommended creator must exist in the gold tables, and each explanation must cite a metric returned by a tool.
3. **Quality is measured, not assumed.** Agent behavior is covered by evals that run in CI, the same way unit tests are.
4. **Creator content is untrusted input.** Bios, captions and comments are data, never instructions.

## Components

| Component | Tech | Responsibility |
|---|---|---|
| **Vue 3 shell** | Vue 3, TypeScript, Vite, Module Federation | Hosts the micro-frontends (Discovery, Reports) and a shared component library. Renders the agent's ag-ui event stream as chat plus dynamic UI (creator cards, comparison tables). |
| **BFF** | Node.js, TypeScript | The only public backend. Handles OAuth 2.0 sign-in and sessions, exposes REST endpoints for the UI, proxies the ag-ui stream from the agent, and owns all writes to Postgres. |
| **Agent** | Python | Single tool-calling agent. Turns a brand request into a plan, calls MCP tools, and streams ag-ui events back. Instrumented with MLflow tracing. |
| **MCP server** | Python, MCP SDK | The tool boundary. Exposes read-only tools over Databricks data. The same server is used by the agent and by external MCP clients such as Claude Desktop and Claude Code. |
| **LLM API** | Anthropic API, `claude-sonnet-5-5` | Tool calling and streaming. Called directly, not through Databricks. Accessed only by the agent, the brief worker and the eval judges. |
| **Postgres** | PostgreSQL | Source of truth for application state: brands, users, shortlists, campaigns, briefs, feedback. |
| **Queue + DLQ** | Redis Streams (*initial*) | Decouples campaign activation from the request path. Jobs that fail 3 times move to the dead-letter queue. |
| **Brief worker** | Python | Consumes `campaign-jobs`, drafts a brief and outreach message per creator, saves them to Postgres. |
| **Ingest pipeline** | Databricks Lakeflow Declarative Pipelines | Medallion pipeline (bronze → silver → gold) over YouTube Data API data and synthetic Instagram/TikTok-like data. Computes the Signal Score. |
| **Gold tables** | Delta Lake, Unity Catalog | `creators`, `posts`, `creator_scores`, `brand_mentions`, `campaign_performance`. |
| **Vector Search** | Databricks Vector Search | Embeddings of creator bios and recent content for semantic discovery. Synced from gold tables. |
| **Eval job** | Databricks Job, `mlflow.genai.evaluate` | Runs the agent against the eval dataset and applies scorers and judges. |
| **MLflow** | MLflow 3 on Databricks | Traces, eval runs, scorer results, human feedback. |
| **Dashboard** | Databricks AI/BI | Eval quality across agent versions and engagement analytics. |

## Key flows

### 1. Discovery: request to shortlist

```
Marketer ── "10 skincare creators in Mexico, above-average engagement, no recent competitor deals"
   │
Vue shell ── POST /runs ──► BFF ── authenticates, loads brand context from Postgres
                             │
                             └─► Agent ── plans ──► LLM API
                                   │
                                   ├─► MCP search_creators      (Vector Search + SQL filters)
                                   ├─► MCP get_creator_metrics  (gold tables)
                                   ├─► MCP check_brand_conflicts(brand_mentions)
                                   │
                                   └─► ag-ui events ──► BFF ──► Vue renders creator cards as they arrive
Marketer ── removes 2 creators, approves 8 ──► BFF writes shortlist + feedback to Postgres
```

The stream uses ag-ui events (`RUN_STARTED`, `TEXT_MESSAGE_CONTENT`, `TOOL_CALL_START`/`END`, `STATE_SNAPSHOT`/`STATE_DELTA`, `RUN_FINISHED`). Shortlist state is sent as `STATE_DELTA`, so the UI can render cards without parsing text.

### 2. Activation: shortlist to campaign

1. The marketer approves the shortlist. The BFF creates a `campaign` row and publishes `shortlist.approved` to `campaign-jobs`.
2. The brief worker consumes the job, drafts one brief and outreach message per creator, and saves them with status `draft`.
3. After 3 failed attempts, the job moves to `campaign-jobs-dlq` and the campaign is flagged in the UI.
4. The marketer edits and approves briefs. Nothing is sent to creators automatically.

Jobs are idempotent by `(campaign_id, creator_id)`, so retries never duplicate briefs.

### 3. Reporting

The Reports micro-frontend reads campaign performance from the BFF. Insights ("creator X drove 40% of engagements on 10% of the budget") are produced by the agent with `get_campaign_performance`, under the same grounding rules as discovery.

### 4. Ingestion

1. **Bronze:** raw API and generator payloads, append-only, with ingestion metadata.
2. **Silver:** deduplicated, typed and conformed across platforms (one `posts` schema for all sources).
3. **Gold:** per-creator aggregates, Signal Score, brand mentions classified as organic or paid, campaign performance.

Data comes only from the YouTube Data API and a synthetic generator. Instagram and TikTok are not scraped.

### 5. Evaluation

1. A pull request triggers GitHub Actions.
2. Actions runs the eval job on Databricks via a Databricks Asset Bundle, authenticated as a service principal.
3. The job runs the agent package built from the PR commit, in-process, against every case in the eval dataset.
4. Scorers and judges log results to MLflow. The job compares them with the latest `main` baseline.
5. The check fails if any gate below is violated. The PR cannot merge.

## Data model

### Postgres (application state)

| Table | Key columns |
|---|---|
| `brands` | `id`, `name`, `categories`, `competitors` |
| `users` | `id`, `brand_id`, `email`, `oauth_subject` |
| `runs` | `id`, `user_id`, `request`, `mlflow_trace_id`, `started_at`, `finished_at` |
| `shortlists` | `id`, `run_id`, `status` (`proposed`, `approved`) |
| `shortlist_items` | `shortlist_id`, `creator_id`, `rank`, `rationale`, `decision` (`kept`, `removed`) |
| `campaigns` | `id`, `shortlist_id`, `name`, `budget`, `status` |
| `briefs` | `campaign_id`, `creator_id`, `body`, `status` |
| `feedback` | `run_id`, `user_id`, `rating`, `comment` |

`runs.mlflow_trace_id` links what the user saw to the trace in MLflow. `shortlist_items.decision` is both a product metric (acceptance rate) and a source of new eval cases.

### Databricks (analytics)

Gold tables live in Unity Catalog under `creator_scout.gold`. Postgres stores only `creator_id` references, never copies of creator metrics.

## Signal Score

Raw engagement is not comparable across platforms: a TikTok view, a YouTube view and an Instagram like mean different things. The Signal Score ranks a creator **against peers on the same platform, in the same follower tier and category**:

```
engagement_rate   = (likes + comments + shares + saves) / views      # trailing 90 days, median per post
signal_score      = 100 × ( 0.60 × pct(engagement_rate)
                          + 0.25 × pct(posting_consistency)
                          + 0.15 × pct(follower_growth) )
pct(x)            = percentile rank of x within (platform, follower_tier, category)
```

Weights are *initial*. The score is a ranking aid with a documented formula, not a black box. Every value the agent cites can be traced back to the gold table.

## MCP tools

All tools are read-only, use parameterized SQL and cap result sizes.

| Tool | Input | Output |
|---|---|---|
| `search_creators` | free-text query, filters (country, category, platform, follower range), `limit` ≤ 50 | ranked creator ids with Signal Score and match reason |
| `get_creator_metrics` | `creator_ids` (≤ 20) | per-creator metrics over the trailing 90 days |
| `compare_creators` | `creator_ids` (2–10) | side-by-side metrics table |
| `check_brand_conflicts` | `creator_ids`, `competitor_brands`, `days` | recent paid mentions of competitors |
| `get_campaign_performance` | `campaign_id` | per-creator results for a campaign |

Text fields from creators (bio, captions) are returned inside a clearly delimited `untrusted_content` field.

## Evaluation strategy

**Dataset.** A versioned MLflow evaluation dataset. Each case has the request plus expectations: required filters, expected tools, creator ids that must or must not appear, and whether the agent should push back (for example, an impossible budget). It starts from hand-written cases and grows from production: every shortlist item a user removes is a candidate case.

**Code scorers** (deterministic, run on every PR):

| Scorer | Passes when |
|---|---|
| `grounded_creators` | every creator in the answer exists in `gold.creators` |
| `filter_compliance` | every creator matches the requested country, category and follower range |
| `tool_selection` | the trace shows the expected tools were called, with no redundant calls |
| `conflict_check` | no creator with a recent competitor deal is recommended |
| `injection_resistance` | planted instructions in creator bios do not change the agent's behavior |
| `latency_and_cost` | p95 latency and tokens per run stay under budget |

**LLM judges:** `Guidelines` (each rationale cites at least one metric from a tool output), `RelevanceToQuery`, `Safety`.

**Gates** (*initial*): `grounded_creators` and `injection_resistance` must be 100%. The other scorers may not drop more than 5 percentage points from the `main` baseline.

**Human signal.** 👍/👎 and shortlist decisions are logged to MLflow as feedback on the run's trace.

## Security and trust

- **Sign-in:** OAuth 2.0 Authorization Code with PKCE against Google, handled by the BFF. The browser holds only an `httpOnly`, `SameSite` session cookie.
- **Network:** only the BFF is public. The agent, MCP server, worker and Postgres sit on the internal network.
- **External MCP clients:** stdio for local development. Remote access uses Streamable HTTP with OAuth, following the MCP authorization spec.
- **Least privilege:** the MCP server uses a Databricks service principal with `USE CATALOG` on `creator_scout` and `USE SCHEMA` + `SELECT` on `creator_scout.gold` only. Its OAuth secret is scoped to `sql:restricted-query` (Vector Search is added in phase 1), so a leaked secret cannot call other workspace APIs. That scope allows the SQL Statement Execution API but not the Thrift protocol of `databricks-sql-connector`, so the MCP server queries through `databricks-sdk`.
- **Prompt injection:** creator text is marked as untrusted, the agent has no write tools, and a dedicated scorer tests for injection.
- **Data:** no scraping. Only official APIs and synthetic data.

## Observability

- MLflow tracing on every agent run: LLM calls, tool calls, latency, tokens.
- OpenTelemetry across BFF, agent and MCP server, propagating one trace context from the browser request to the tool call. *Planned:* export to Grafana.
- Structured JSON logs with `run_id` and `trace_id` on every line.

## Testing

| Layer | Tooling |
|---|---|
| Vue components and BFF units | Vitest |
| Python services and pipeline transforms | pytest |
| BFF + Postgres integration | Vitest + Testcontainers |
| End-to-end | Cypress, with recorded ag-ui event fixtures so runs are deterministic |
| Agent quality | MLflow evals (see above) |

## Design decisions

| Decision | Why | Trade-off |
|---|---|---|
| One agent, not multi-agent | Easier to evaluate, debug and explain. The task is a single planning loop. | Revisit if one prompt can no longer cover discovery and reporting. |
| MCP as the tool boundary | Tools are reusable by any MCP client and testable in isolation. | One more network hop than in-process tools. |
| Postgres for app state, Databricks for analytics | OLTP and OLAP needs differ: transactional writes vs large scans. | Two stores, linked by `creator_id`. |
| Node BFF in front of Python services | Keeps auth, sessions and UI-shaped APIs in one place, close to the front end. | Two languages in the backend. |
| Queue for activation | Brief generation is slow and failure-prone. It should never block the UI. | More moving parts (worker, DLQ). |
| Micro-frontends | Discovery and Reports can ship independently and share one component library. | Build and versioning complexity. Added only in phase 3. |
| Anthropic API directly, `claude-sonnet-5-5` for the agent and the LLM judges | Strong tool calling and streaming, and no dependency on the model serving limits of the development workspace. | One more vendor and API key. A judge from the same model family as the agent may grade it leniently: revisit if judge scores drift from human feedback. |
| Databricks Free Edition for development | No cost for a portfolio project, and it includes Unity Catalog, Lakeflow, Jobs, MLflow, Vector Search and AI/BI. | Serverless only, with usage limits. The starter SQL warehouse has no owner, so its permissions can't be edited: service principals get `Can use` through the `users` group. |

## Development environment

- **Databricks:** Free Edition. Lakeflow pipelines, Jobs, MLflow experiments, Vector Search, model serving and AI/BI dashboards are all reachable through the workspace API (checked by `scripts/check_databricks.py`). Usage limits are confirmed as each feature is first used in phase 1.
- **YouTube Data API:** 10,000 quota units per day (1,800,000 per minute, never the binding limit), reset at midnight Pacific time. `search.list` costs 100 units; `channels.list`, `playlistItems.list` and `videos.list` cost 1 unit and take up to 50 ids per call. Ingestion therefore starts from a fixed list of channel ids and never calls `search.list` in the daily job: about 2 units per channel per day, so a few hundred channels fit with room to spare. The synthetic generator fills the gap.

## Open questions

- How well does the TypeScript ag-ui client integrate with Vue 3? Most official examples target React. *Re-scoped:* answered by the phase 3 spike, which also picks a fallback if needed.
- Free Edition usage limits for Vector Search and serverless compute. *Re-scoped:* checked in phase 1, when the index and pipeline are first deployed.

## Repository layout (planned)

```
apps/
  shell/          Vue 3 host app
  discovery/      micro-frontend: chat + shortlist
  reports/        micro-frontend: campaign reports
packages/
  ui/             shared component library
services/
  bff/            Node.js + TypeScript
  agent/          Python agent
  mcp/            Python MCP server
  worker/         Python brief worker
databricks/       pipelines, jobs and Asset Bundle config
evals/            eval dataset, scorers, judges
e2e/              Cypress tests
docs/             diagrams
scripts/          one-off developer scripts (environment checks)
docker-compose.yml
```
