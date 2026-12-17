# HeatCheck

**Early-warning markdown risk platform for retail product families.**

> HeatCheck is an independent portfolio project, not affiliated with Nike, Inc. Built on public H&M data for non-commercial, academic use.

Retail planners often detect franchise oversupply too late—after desirability softens and clearance markdowns are unavoidable. HeatCheck scores every product family weekly for the probability of a market-adjusted markdown onset within the next 4 weeks, explains each flag using SHAP-derived numeric reasons, and exposes those insights through a Java 21 / Spring Boot platform, a React dashboard, and a grounded tool-calling LLM agent.

---

## Hero Results (Real Measured Runs Only)

Every metric below traces directly to a committed artifact. Nothing is fabricated or smoothed over.

| Area | Measured Result | Source Artifact |
|---|---|---|
| **ML Validation (Post-Hoc v2, 4 rolling folds, `gap = 5w`)** | `lightgbm_oof_sigmoid`: **PR-AUC `0.2783`** (`95% CI [0.2273, 0.3188]`), **P@50 `0.2881`** (`+13.4pp` over `calendar_age`), **Median Lead Time `3.0` weeks** (`5.5%` detection rate at matched top-50/wk capacity), **Brier `0.0817`** | [metrics/baseline.json](metrics/baseline.json), [Evaluation Report](docs/evaluation-report.md) |
| **ML Untouched Holdout (v1, `2020-06-01`–`2020-08-17`, SPENT)** | **FAIL vs. `calendar_age`** (`PR-AUC 0.1805` vs `0.2413`, `P@50 0.0933` vs `0.1367`, Brier `0.1032` vs `0.1053`). Read-only diagnostics proved v1 isotonic calibration tied `63.4%` of holdout rows at `0.1778`. Holdout is spent and preserved verbatim; v2 fixes are labeled post-hoc. | [Evaluation Report](docs/evaluation-report.md), [ADR-0011](docs/adr/0011-raw-vs-calibrated-scoring-and-top-k-flagging.md) |
| **`ml-service` Container Latency (`n = 200`, warm-up excluded)** | `POST /score` **p95 `3.28 ms`**, `POST /explain` **p95 `10.01 ms`**, `POST /whatif` **p95 `3.39 ms`** (real LightGBM container, in-memory snapshot) | [Performance Report](docs/performance.md) |
| **`core-api` k6 Load & JFR Profiling (`22,503` real rows)** | Watchlist (`60 req/s`) **median p95 `4.53 ms`** (SLO `< 200 ms`), Burst (`120 req/s`) **median p95 `5.28 ms`** (`73.82 req/s`), `0.00%` 5xx. JFR caught `Parser.parseJdbcSql` on cache hits; fixing cache-before-DB dropped warm avg from `88–174 ms` to `4.1–4.9 ms`. | [Performance Report](docs/performance.md) |
| **Chaos Resilience (`ml-service` & Redis outages)** | Run 1 caught a real Resilience4j bug (WSL2 clock jump wedged breaker `OPEN`); fixed with monotonic `System.nanoTime()`. Run 2 passed all criteria: fast `503` (`18–21 ms`), Watchlist `200`, stale SHAP fallback `200`, automatic recovery, and Redis Postgres fallback (`0%` 5xx). | [Chaos Postmortem](docs/postmortem-chaos-ml-outage.md) |
| **Frontend Accessibility & Perf (Production Nginx Build)** | **0 serious/critical** axe WCAG 2.2 AA violations across all 6 routes; Lighthouse Accessibility **`96–100`** (`scrollable-region-focusable` fixed in Phase 7a); Public route Perf **`97`** (via gzip + `React.lazy`). Manual keyboard checklist pending owner sign-off. | [Accessibility Audit](docs/accessibility.md) |
| **Weekly Drift Monitoring (PSI/KS)** | Real latest week (`2020-05-25`) flags **`CRITICAL`** (`max_psi = 10.3485`, `score_psi = 2.5589`), exported via `core-api` Prometheus gauge and tested with `promtool test rules` in CI. | [metrics/drift_latest.json](metrics/drift_latest.json), [ADR-0028](docs/adr/0028-drift-detection-and-prometheus-export.md) |
| **Agent Eval & Guardrails (Phase 5c Live — Free-Tier `gemini-3.5-flash-lite`)** | Frozen `eval-test-v1` (`28 × 3 = 84` live trials, `0%` infra errors, `0` drift, `$0.00` free tier): **Overall `24/28 (85.7%)`**, **Claims `28/28 (100%)`**, **Tool Selection `24/28 (85.7%)`**, **Injection `0/12`**, **Verifier FP `3/84 (3.6%)`**, **Regen `9.5%`**, **`p95 = 9.57s`**. **Honest FAIL:** `ambiguous` clarification `2/4 (50.0% < 75%)` (proactively answered top families). *(Free-tier model caveat; global SSE `AgentDrawer` shipped in Phase 6b.)* | [Evaluation Report](docs/evaluation-report.md), [Frozen Criteria](docs/agent-eval-criteria.md) |
| **Infrastructure as Code** | Helm chart linted & templated in CI (local `kind` not run); AWS reference Terraform validated in CI (`fmt`, `validate`, `tflint`, `trivy config` — **IaC validated, not deployed**). | [ADR-0029](docs/adr/0029-helm-kind-and-terraform-iac.md) |

### Visual Evidence

| Precision-Recall Curves (Validation Folds) | HeatCheck Watchlist Dashboard (Desktop) |
|---|---|
| ![Precision-Recall curves vs baselines](docs/figures/phase-2/pr_curves.png) | ![HeatCheck Watchlist desktop screenshot](docs/screens/watchlist-desktop.png) |

---

## Architecture

```text
H&M CSV ──► ingest (Python, DuckDB) ──► Parquet lake (raw / curated / features)
                                              │
                          label + feature pipeline (DVC stages)
                                              │
                    train + backtest (LightGBM, MLflow) ──► model registry (MLflow)
                                              │
 ┌───────────────────────────┐        ┌───────▼────────┐
 │ scoring job (weekly, batch)├──────►│ ml-service      │  FastAPI: /score, /explain, /whatif
 └─────────────┬─────────────┘        └───────▲────────┘
               │ publishes                    │ REST (timeouts, retries, circuit breaker)
        Kafka topic heatcheck.flags.v1        │
               │                      ┌───────┴─────────────────────────┐
               ▼                      │ core-api (Java 21, Spring Boot)  │
        flag-consumer (idempotent) ──►│ families, flags, simulations,    │
                                      │ auth, rate limiting, agent       │
                                      └───────┬───────────┬──────────────┘
                                              │           │
                                         PostgreSQL     Redis (cache, rate limit)
                                              │
                               React dashboard (TypeScript)  ◄── SSE chat from agent
 Cross-cutting: OpenTelemetry → Prometheus / Grafana / Loki; MLflow; GitHub Actions
```

See [docs/design-doc.md](docs/design-doc.md) and [docs/adr/README.md](docs/adr/README.md) (29 ADRs) for detailed architecture decisions.

---

## Quickstart (< 10 Minutes, No 3.5 GB Dataset Required for Demo)

### Option A — Documented `demo` Profile (Recommended for Local Walkthrough)

```bash
# 1. Start Postgres, Redis, Redpanda, demo-ml-stub, core-api-demo (8081), and web-demo (3000)
docker compose --profile demo up -d --build postgres redis redpanda demo-ml-stub core-api-demo web-demo

# 2. Seed 60 weekly score rows + model health summary
python scripts/seed_demo.py

# 3. Open http://localhost:3000 and click "Continue as Planner" (in-memory dev JWT; refresh logs out)
```

> **Note:** On Windows if host port `5432` is already occupied, prefix with `$env:POSTGRES_PORT="55432";`. The `demo` profile explicitly sets `SPRING_PROFILES_ACTIVE=dev` on `core-api-demo` and uses fixture-backed `demo-ml-stub` (not real LightGBM `ml-service`) enforcing `[p1, p99]` bounds from `metrics/whatif_bounds.json`. Consequently, the demo/CI Playwright E2E `422` test proves `core-api` + UI handling only, not real `ml-service` inference.

### Option B — Full Pipeline & Default Stack

1. Copy `.env.example` to `.env` and set `KAGGLE_API_TOKEN` (or place raw H&M CSVs in `data/raw/`).
2. Run local checks and data ingest:
   ```bash
   # macOS/Linux (or Git Bash with make):
   make data && make lint && make test && make up

   # Windows PowerShell:
   ./scripts/task.ps1 data; ./scripts/task.ps1 lint; ./scripts/task.ps1 test; ./scripts/task.ps1 up
   ```
3. **Default (`docker compose up`):** Starts `postgres`, `redis`, `redpanda`, `ml-service`, `core-api`, and `web`. **The Spring `dev` profile is NOT enabled by default** — `POST /v1/dev/token` returns HTTP `404` under `default` and `prod` profiles.

---

## Limitations (Stated Up Front)

- **Fashion retail, not sneakers:** Validated on the public H&M Personalized Fashion Recommendations dataset (`31.79M` transactions). It demonstrates a *method*, not evidence that the model works on Nike data.
- **No inventory levels:** Oversupply is inferred from price movement and sales velocity rather than stock-on-hand.
- **Anonymized, normalized prices:** Markdown onset is inferred from market-adjusted, like-for-like price drops, not an explicit discount flag.
- **Two-year history:** Seasonality is learned from roughly one repeat of each season; validation folds contain no summer clearance period, and the spent holdout excludes December.
- **Purchase events only:** No clicks, impressions, or add-to-cart funnel signals.
- **Non-commercial / academic license:** Built on public H&M competition data for non-commercial, academic portfolio use.
- **What-if is sensitivity analysis:** Counterfactual sliders measure model sensitivity within `[p1, p99]` training bounds, not causal effect.
- **Qualitative Nike case study:** Designed for static Google Trends exports (owner-supplied CSVs, no scraping) as a demand-interest proxy, not saturation.

---

## Documentation Index

- **Architecture & Decisions:** [Design Document](docs/design-doc.md) · [ADR Index (29 ADRs)](docs/adr/README.md)
- **Data & ML:** [Data Card](docs/data-card.md) · [Label Specification](docs/label-spec.md) · [Label Validation](docs/label-validation.md) · [Model Card](docs/model-card.md) · [Evaluation Report](docs/evaluation-report.md)
- **Agent & Evals:** [Agent Eval Criteria (Draft)](docs/agent-eval-criteria.md)
- **Performance, Reliability & Ops:** [Performance & JFR Report](docs/performance.md) · [Chaos Postmortem](docs/postmortem-chaos-ml-outage.md) · [Operations Runbook](docs/runbook.md) · [Accessibility & Lighthouse Audit](docs/accessibility.md)
- **Interview & Walkthroughs:** [Interview Prep & Honest Resume Bullets](docs/interview-prep.md) · [Phase 8 Walkthrough](docs/walkthrough/phase-8.md) · [All Phase Walkthroughs](docs/walkthrough/)

---

*HeatCheck is an independent portfolio project, not affiliated with Nike, Inc. Built on public H&M data for non-commercial, academic use.*
