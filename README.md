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
