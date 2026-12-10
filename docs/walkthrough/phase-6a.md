# Phase 6a Walkthrough — React Dashboard Foundation, Design Tokens & Core Pages

## What We Built

Phase 6a builds the entire **HeatCheck** React 18 + TypeScript dashboard (`web/`) except the `AgentDrawer` UI (explicitly deferred to Phase 6b until live Phase 5c agent results exist), along with the minimal `core-api` endpoints and CI contract gates required to serve real data with zero fabrication.

### 1. Architecture Decisions Recorded
- **[ADR-0025](../adr/0025-frontend-design-tokens-and-dev-auth.md):** Monochrome Nike-inspired CSS variable tokens (`web/src/styles/tokens.css`), self-hosted open font substitutes (`@fontsource/barlow-condensed` + `@fontsource/inter`), no Nike trademarks/logos, persistent non-affiliation footer, and in-memory-only dev JWT auth (`POST /v1/dev/token`, 15-minute TTL, active only under `dev`/`test` profiles; returns `404` under `default`/`prod`). Real OIDC/IdP is explicitly out of scope.
- **[ADR-0026](../adr/0026-openapi-ts-contract-and-sse-parser.md):** Two-hop CI drift gate (`core-api` live `/v3/api-docs` == committed `core-api/openapi.json`, and `openapi-typescript` output == committed `web/src/api/generated.ts`), plus a hand-typed incremental SSE parser (`web/src/api/sse.ts`) using `fetch()` streaming and ADR-0022 error codes.

### 2. Minimal Backend & Data-Audit Extensions (`core-api` + `metrics/`)
- **`POST /v1/dev/token`** (`DevAuthController.java`): `@Profile({"dev", "test"})` HS256 JWT issuer (15-min TTL). Tested in `DevAuthControllerTest` to return `200` under `dev` and **`404`** under both `default` and `prod` profiles.
- **`PATCH /v1/flags/{id}` note length cap**: `@Size(max = 500)` enforced on `UpdateFlagRequest.note` (5,000-char note returns `400 application/problem+json`, verified in `CoreApiWebTest`) and mirrored in the UI (`maxLength={500}` + live `N / 500` counter).
- **`GET /v1/model/metrics` extended**: Serves `baselineReport` (`metrics/baseline.json`), `modelHealthSummary` (`metrics/model_health_summary.json` — verbatim Phase 2 v1 holdout + Phase 2.5 post-hoc validation + per-fold lift tables), and `whatIfBounds` (`metrics/whatif_bounds.json`, verified by `test_committed_whatif_bounds_matches_serving_model_metadata` to match `lgbm-oof-sigmoid-v2` `metadata.json`). `driftStatus` honestly reports `"TBD (measure in Phase 7)"`.
- **OpenAPI drift gate**: `FlagConsumerRedpandaIntegrationTest.publishesOpenApiContractAtApiDocsEndpoint()` now fails CI if live `/v3/api-docs` drifts from committed `core-api/openapi.json`.
- **Elements intentionally cut (zero invented data):** Watchlist sparkline, historical markdown onset markers, and active variant count time-series chart were omitted because `core-api` does not serve those series.

### 3. Frontend (`web/`)
- **SSE Parser (`web/src/api/sse.ts`)**: Hand-typed incremental parser ready for Phase 6b (`AgentDrawer`), tested for split chunks, CRLF (`\r\n`), multi-line `data:`, unknown event ignore, and `UNKNOWN_SCHEMA_VERSION` error.
- **API Client (`web/src/api/client.ts`)**: In-memory Bearer token injection, RFC 9457 `ProblemDetail` parsing, `Retry-After` parsing, and TanStack Query configured to **never retry `401`/`403`/`422`/`429`**.
- **Pages:**
  - `/login` (`LoginPage`): Dev token login, documents that refreshing the page logs out, hides `ADMIN` role unless `VITE_ENABLE_ADMIN_LOGIN=true`, redirects back to the previous page after sign-in.
  - `/` (`WatchlistPage`): Condensed uppercase `HEAT CHECK` title, summary `MetricTile`s, `minRisk` filter on `calibrated_prob`, server-paginated table (no virtualization), 4-week horizon `RiskBadge`s with color + symbol + text.
  - `/families/:id` (`FamilyDetailPage`): Hero risk labeled `"model-estimated chance of markdown within 4 weeks"` + `"What this is not"` line (`raw_score` omitted from hero), 6-week `RiskTimeline` with `In-Sample (<= 2020-04-20)` badges and `Flagged (Top-50)` markers, `ShapWaterfall` in explicit `log-odds` units, stale banner showing **data age**, 500-char disposition form, and `WhatIfPanel` (`"model training range (p1-p99)"` slider labels, 300ms debounce, `AbortController`, fresh `Idempotency-Key` per edit set, distinct `422` no-retry vs `503` vs `429` states).
  - `/model` (`ModelHealthPage`): Renders all 4 baselines + v1 holdout loss verbatim in server order, labels v2 validation as post-hoc (holdout previously consumed), places detection rate beside median lead time (`N/A` when null), displays per-fold lift, and notes that the served model is trained on more data than the fold models.
  - `/case-study` (`CaseStudyPage`): Caveat banner, nominative-use note, export metadata slots, and `EmptyState` until owner-supplied Google Trends CSVs are dropped into `web/public/case-study/`.
  - `/about` (`AboutPage`): Honest limitations list from Section 1.
- **Security & Tooling:** Untrusted strings rendered purely as React text nodes (MSW XSS test confirms `<script>` and `onerror` payloads never execute and zero `<script>` elements exist in the DOM; `DOMPurify` deferred to 6b when markdown answers arrive). Storybook skipped per plan. `npm audit --audit-level=high` reports 0 vulnerabilities.
- **Demo/CI E2E Caveat (Phase 6c):** Playwright E2E against `docker compose --profile demo` uses `demo-ml-stub` (not the real LightGBM `ml-service`), so the E2E HTTP `422` check proves `core-api` + UI handling only. Real `ml-service` integration is covered by Phase 3/4 contract tests and Phase 7 chaos/load testing.

## How to Explain This in an Interview
1. **Why two-hop OpenAPI codegen in CI?** Because breaking API changes between a Java backend and a TypeScript frontend usually slip through silently. By asserting `core-api` live `/v3/api-docs` == `core-api/openapi.json` in Gradle and `openapi-typescript` output == `web/src/api/generated.ts` in npm, any un-synced field rename breaks the PR before merge.
2. **Why store the dev JWT in React memory instead of `localStorage`?** To avoid XSS token exfiltration via `localStorage` and keep the dev auth model honest: a refresh logs out, `/v1/dev/token` returns `404` outside `dev`/`test`, and a real IdP is documented as out of scope.
3. **Why does What-If use debounce + `AbortController` + fresh `Idempotency-Key`?** Dragging a slider fires rapid events. Debouncing (300ms) avoids flooding `ml-service`, `AbortController` prevents out-of-order responses from overwriting newer edits, and a fresh `Idempotency-Key` per distinct edit set respects `core-api`'s `409` idempotency-conflict contract while preventing duplicate writes on retries.
