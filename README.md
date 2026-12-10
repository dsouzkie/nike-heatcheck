# HeatCheck

**Early-warning markdown risk platform for retail product families.**

> HeatCheck is an independent portfolio project, not affiliated with Nike, Inc. Built on public H&M data for non-commercial, academic use.

Retail planners often detect franchise oversupply too late—after desirability softens and clearance markdowns are unavoidable. HeatCheck scores every product family weekly for the probability of markdown onset within the next $N$ weeks, explains each flag using SHAP-derived numeric reasons, and exposes those insights through a Java 21 / Spring Boot platform, a React dashboard, and a grounded tool-calling LLM agent.

---

## Hero Result

- **Median lead time vs. best baseline:** `TBD (measure in Phase 2)`
- **Precision@20 (weekly review capacity):** `TBD (measure in Phase 2)`
- **Core API watchlist p95 latency:** `TBD (measure in Phase 7)`
- **Agent numeric groundedness (40+ golden cases):** `TBD (measure in Phase 5)`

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

See [docs/design-doc.md](docs/design-doc.md) and [docs/adr/](docs/adr/) for detailed architecture decisions.

---

## Quickstart

1. Copy `.env.example` to `.env` and set `KAGGLE_USERNAME` / `KAGGLE_KEY` (or place raw H&M CSVs in `data/raw/`).
2. Run local checks and data ingest:
   ```bash
   # On macOS/Linux (or Git Bash with make):
   make data
   make lint
   make test
   make up

   # On Windows PowerShell (without make):
   ./scripts/task.ps1 data
   ./scripts/task.ps1 lint
   ./scripts/task.ps1 test
   ./scripts/task.ps1 up
   ```

### Docker Compose Profiles (Default vs. Demo)

- **Default (`docker compose up`):** Starts `postgres`, `redis`, `redpanda`, `ml-service`, `core-api`, and `web` (`http://localhost:3000`). **The Spring `dev` profile is NOT enabled by default** — `POST /v1/dev/token` returns HTTP `404` under default and `prod` profiles.
- **Documented `demo` profile (local walkthrough & Playwright E2E, no 3.5 GB dataset download required):**
  ```bash
  docker compose --profile demo up -d --build postgres redis redpanda demo-ml-stub core-api-demo web-demo
  python scripts/seed_demo.py
  # Open http://localhost:3000 and sign in with the dev token (in-memory session only)
  ```
  The `demo` profile explicitly sets `SPRING_PROFILES_ACTIVE=dev` on `core-api-demo` (port `8081`) and runs a fixture-backed `demo-ml-stub` (not the real LightGBM `ml-service`) enforcing the committed `[p1, p99]` bounds from `metrics/whatif_bounds.json`. Consequently, the demo/CI Playwright E2E `422` test proves `core-api` + UI handling only, not real `ml-service` inference.

---

## Limitations (Stated Up Front)

- **Fashion retail, not sneakers:** Validated on the public H&M Personalized Fashion Recommendations dataset. It demonstrates a *method*, not evidence that the model works on Nike data.
- **No inventory levels:** Oversupply is inferred from price movement and sales velocity rather than stock-on-hand.
- **Anonymized, normalized prices:** Markdown onset is inferred from like-for-like price drops, not an explicit discount flag.
- **Two-year history:** Seasonality is learned from roughly one repeat of each season.
- **Purchase events only:** No clicks, impressions, or add-to-cart funnel signals.
- **Non-commercial / academic license:** Built on public H&M competition data for non-commercial, academic portfolio use.
- **What-if is sensitivity analysis:** Counterfactual sliders measure model sensitivity, not causal effect.
- **Qualitative Nike case study (Phase 8):** Uses static Google Trends exports as a demand-interest proxy, not saturation.

---

## Documentation

- [Design Document](docs/design-doc.md)
- [Architecture Decision Records](docs/adr/)
- [Data Card](docs/data-card.md)
- [Phase 0 Walkthrough](docs/walkthrough/phase-0.md)

---

*HeatCheck is an independent portfolio project, not affiliated with Nike, Inc. Built on public H&M data for non-commercial, academic use.*
