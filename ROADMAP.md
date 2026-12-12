# Roadmap

Task checklist for building Creator Scout. Phases run in order. A phase is done when every item is checked and its **Done when** statement is true.

Design details live in [ARCHITECTURE.md](ARCHITECTURE.md). If a task changes the design, update that file in the same change.

**Current phase:** 1 – Data and tools

---

## Phase 0 – Foundations

Goal: a repository, accounts and tooling that every later phase can rely on.

- [x] Initialize git, add `.gitignore` (Python, Node, `.env`, `.databricks/`) and push to GitHub
- [x] Add `.env.example` with placeholder values for every secret the project will use
- [x] Install pnpm via Corepack (`corepack enable pnpm`) and uv
- [x] Add root `ruff` config and a CI workflow that lints on every pull request
- [x] Create a Databricks workspace and confirm which features the plan includes: Lakeflow pipelines, Jobs, Vector Search, MLflow, AI/BI dashboards
- [x] Create the Unity Catalog catalog `creator_scout` with schemas `bronze`, `silver`, `gold`
- [x] Create a service principal with `SELECT` on `gold` only, for the MCP server
- [x] Create a YouTube Data API key and note the daily quota
- [x] Choose the LLM provider and model, and record the choice in ARCHITECTURE.md
- [x] Resolve or re-scope each item in ARCHITECTURE.md › Open questions

**Done when:** the CI workflow passes on an empty pull request, and a local script can query the `creator_scout` catalog with credentials from `.env`.

---

## Phase 1 – Data and tools

Goal: clean creator data in Databricks and an MCP server that exposes it safely.

### Data
- [ ] Synthetic data generator, seeded for reproducibility: creators, posts for Instagram-like, TikTok-like and YouTube platforms, brand mentions (organic and paid), campaign performance
- [ ] Include synthetic creators whose bios contain planted instructions, for the injection evals
- [ ] YouTube ingestion job into `bronze`, incremental and within quota
- [ ] `silver`: deduplicate, type and conform all sources into one `posts` schema, with data quality expectations
- [ ] `gold` tables: `creators`, `posts`, `creator_scores`, `brand_mentions`, `campaign_performance`
- [ ] Signal Score: implementation, unit tests, and a check that the score distribution is comparable across platforms
- [ ] Vector Search index over creator bios and recent content, synced from `gold`
- [ ] Databricks Asset Bundle that deploys the pipeline and jobs

### MCP server
- [ ] Python MCP server with `search_creators`, `get_creator_metrics`, `compare_creators`, `check_brand_conflicts`, `get_campaign_performance`
- [ ] Parameterized SQL, result caps, creator text returned inside `untrusted_content`
- [ ] pytest suite for every tool against fixture data
- [ ] Connect it to Claude Code over stdio and try real queries

**Done when:** an MCP client can answer "find skincare creators in Mexico with above-average engagement" through real tool calls on `gold` data.

---

## Phase 2 – Agent and evals

Goal: a measured agent, with a recorded baseline.

### Agent
- [ ] Python tool-calling agent that consumes the MCP server
- [ ] System prompt with the grounding rules: only recommend creators returned by tools, cite a metric in every rationale
- [ ] MLflow tracing on every run (LLM calls, tool calls, latency, tokens)
- [ ] CLI entry point to run a single request locally

### Evals
- [ ] Eval dataset v1 in MLflow with at least 30 hand-written cases covering: plain discovery, strict filters, competitor conflicts, impossible requests, prompt injection
- [ ] Code scorers: `grounded_creators`, `filter_compliance`, `tool_selection`, `conflict_check`, `injection_resistance`, `latency_and_cost`
- [ ] LLM judges: `Guidelines` (rationale cites metrics), `RelevanceToQuery`, `Safety`
- [ ] Eval job on Databricks, deployed with the Asset Bundle
- [ ] Run the baseline and record the scores
- [ ] Improve at least one weak scorer and record the before and after numbers

**Done when:** one command runs the full eval and logs it to MLflow, and the baseline plus one measured improvement are recorded.

---

## Phase 3 – Product

Goal: a marketer can sign in, ask for creators and approve a shortlist in the browser.

### Spike
- [ ] Prove the ag-ui TypeScript client works in Vue 3 with a minimal streaming page. If it doesn't, decide on a fallback and update ARCHITECTURE.md

### Front end
- [ ] pnpm workspace with `apps/shell` (Vue 3, Vite, TypeScript strict) and `packages/ui`
- [ ] Components: chat, creator card, comparison table, approve bar
- [ ] Discovery flow: request → cards stream in → keep or remove → approve
- [ ] 👍/👎 feedback on each run

### BFF and data
- [ ] Node/TypeScript BFF with Google OAuth 2.0 + PKCE and `httpOnly` session cookies
- [ ] `POST /runs` proxying the agent's ag-ui stream, and shortlist approval endpoints
- [ ] Postgres schema and migrations: `brands`, `users`, `runs`, `shortlists`, `shortlist_items`, `feedback`
- [ ] Agent emits ag-ui events, with shortlist state sent as `STATE_DELTA`
- [ ] Feedback and shortlist decisions logged to the run's MLflow trace
- [ ] Record timestamps to measure time to an approved shortlist

### Local stack
- [ ] Docker Compose for BFF, agent, MCP server and Postgres

**Done when:** sign-in → request → streamed shortlist → approval works end to end on `docker compose up`.

---

## Phase 4 – Quality gates

Goal: nothing reaches `main` without tests and evals passing.

- [ ] Vitest for Vue components and BFF routes
- [ ] BFF + Postgres integration tests with Testcontainers
- [ ] Record ag-ui event fixtures and write Cypress tests for the discovery flow
- [ ] GitHub Actions: lint, type check, unit and integration tests, Cypress
- [ ] GitHub Actions: run the eval job on Databricks and compare with the `main` baseline using the gates in ARCHITECTURE.md
- [ ] Branch protection that requires all checks

**Done when:** a deliberately broken pull request (for example, one that lets the agent invent a creator) is blocked by CI.

---

## Phase 5 – Full loop

Goal: activation and reporting complete the discover → activate → report loop.

### Activation
- [ ] Redis Streams queue `campaign-jobs` with 3 retries and `campaign-jobs-dlq`
- [ ] Approval creates a campaign and publishes `shortlist.approved`
- [ ] Python worker drafts one brief and outreach message per creator, idempotent by `(campaign_id, creator_id)`
- [ ] UI to review, edit and approve briefs, and a flag for campaigns with failed jobs

### Reporting
- [ ] Reports view with per-creator campaign results
- [ ] Grounded insights from the agent via `get_campaign_performance`
- [ ] Eval cases and scorers for reporting answers

**Done when:** an approved shortlist produces draft briefs, a failed job lands in the DLQ, and a campaign report shows insights that pass the evals.

---

## Phase 6 – Scale-out

Goal: the production-grade extras the target role values.

- [ ] Split the front end into micro-frontends (`shell`, `discovery`, `reports`) with Module Federation, sharing `packages/ui`
- [ ] OpenTelemetry across BFF, agent and MCP server with one trace from request to tool call
- [ ] Optional: export traces and metrics to Grafana
- [ ] Databricks AI/BI dashboard: eval quality across agent versions and engagement analytics

**Done when:** Discovery and Reports build and deploy independently, and one user request can be followed across all services in a single trace.

---

## Phase 7 – Portfolio

Goal: the project tells its story in under five minutes.

- [ ] README "Results" section: baseline vs current eval scores and the story of one measured fix
- [ ] Time to an approved shortlist, measured on a few sample requests
- [ ] Screenshots or a GIF of the discovery flow
- [ ] A two-minute demo video
- [ ] Architecture diagram and banner updated to match what was built
- [ ] Short write-up of the main design decisions and what you would do next
- [ ] Remove "work in progress" from the README

**Done when:** someone new can understand what the project does, how it is built and how quality is measured from the README alone.
