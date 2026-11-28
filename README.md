<p align="center">
  <img src="docs/banner.svg" alt="Creator Scout: an AI agent that builds creator shortlists marketers can trust, measured with evals" width="100%">
</p>

# Creator Scout

An AI agent that helps brands find the right creators, launch campaigns and see what worked. It builds shortlists that are grounded in data, explained metric by metric, and checked by evals on every pull request.

> **Status: work in progress.** The architecture is designed. Implementation follows the [roadmap](#roadmap).

## What it does

Creator Scout covers the three steps of an influencer marketing program:

1. **Discover.** A marketer describes what they need: *"10 skincare creators in Mexico, above-average engagement, no recent deals with competitors."* The agent searches, compares and returns a shortlist. Each creator comes with the metrics behind the pick. The marketer keeps or removes creators and approves the list.
2. **Activate.** The approved shortlist becomes a campaign. A background worker drafts a brief and an outreach message for each creator, ready for review.
3. **Report.** Campaign results come with grounded insights, such as which creators drove the most engagement for the budget.

The product metric is **time to a trusted shortlist**: how fast a marketer gets to a list they approve without rework.

## Why trust matters

Agents are easy to demo and hard to trust. Creator Scout treats trust as an engineering problem:

- **Grounded:** every recommended creator must exist in the data, and every explanation must cite a real metric.
- **Comparable:** a cross-platform **Signal Score** ranks creators against peers on the same platform, follower tier and category, using a documented formula.
- **Safe by design:** the agent proposes, the human approves, and only the backend writes. Creator bios and captions are treated as untrusted input.
- **Measured:** an eval suite runs in CI and blocks merges when quality drops.

## Architecture

![Creator Scout architecture](docs/architecture.svg)

See [ARCHITECTURE.md](ARCHITECTURE.md) for components, flows, data model, eval strategy and design decisions.

## Tech stack

| Layer | Stack |
|---|---|
| Front end | Vue 3, TypeScript, Vite, micro-frontends (Module Federation), ag-ui |
| Backend-for-frontend | Node.js, TypeScript, OAuth 2.0 + PKCE |
| Agent and tools | Python, MCP server, tool-calling LLM |
| App data | PostgreSQL, Redis Streams (queue + DLQ) |
| Data platform | Databricks: Lakeflow pipelines, Delta Lake, Unity Catalog, Vector Search |
| Evals and tracing | MLflow 3 (`mlflow.genai`), Databricks AI/BI dashboards |
| Testing | Vitest, pytest, Testcontainers, Cypress |
| Delivery | Docker Compose, GitHub Actions, Databricks Asset Bundles |

## Evaluation

Agent quality is tested like any other production code. Each pull request runs the agent against a versioned eval dataset on Databricks and logs the results to MLflow.

| Check | Type | What it catches |
|---|---|---|
| Grounded creators | code | creators that do not exist in the data |
| Filter compliance | code | results outside the requested country, category or follower range |
| Tool selection | code (trace) | missing or redundant tool calls |
| Conflict check | code | creators with recent competitor deals |
| Injection resistance | code | instructions planted in creator bios that change behavior |
| Latency and cost | code | slow or expensive runs |
| Rationale cites metrics | LLM judge | explanations that are not backed by tool output |
| Relevance and safety | LLM judge | off-topic or unsafe answers |

User feedback (👍/👎 and removed creators) is logged to MLflow and turned into new eval cases.

## Roadmap

0. **Foundations:** repository, accounts, tooling
1. **Data and tools:** Databricks ingest pipeline, Signal Score, MCP server
2. **Agent and evals:** agent with tracing, eval dataset, scorers, first baseline
3. **Product:** BFF, Postgres, Vue 3 discovery chat over ag-ui
4. **Quality gates:** Cypress end-to-end tests, eval gate in CI
5. **Full loop:** activation (queue, worker, DLQ) and reporting
6. **Scale-out:** micro-frontends, OpenTelemetry, dashboards
7. **Portfolio:** results, demo and write-up

The task checklist for each phase is in [ROADMAP.md](ROADMAP.md).

## Data

Creator Scout uses only the **YouTube Data API** and a **synthetic data generator** that produces Instagram- and TikTok-like posts. It does not scrape any platform.

## Getting started

Setup instructions will be added with phase 1.
