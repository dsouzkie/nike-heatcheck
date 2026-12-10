# HeatCheck — System Design Document

Status: Outline (Phase 0) — sections marked `TBD` will be populated with measured evidence in Phases 1–7.

---

## 1. Goals & Non-Goals

### Goals
- Predict weekly markdown-onset risk within $N \in \{2, 4, 6\}$ weeks (primary $N = 4$) per retail product family (`product_code`) without temporal leakage.
- Provide deterministic, human-readable SHAP-derived reasons for every flagged family and interactive counterfactual sensitivity ("what-if") re-scoring.
- Deliver a Java 21 / Spring Boot platform (`core-api`) designed to degrade gracefully with versioned REST APIs, Kafka-based flag ingestion, Redis caching/rate limiting, and full OpenTelemetry observability.
- Provide a grounded, tool-calling LLM agent with numeric verification and an automated evaluation harness.

### Non-Goals
- Causal demand elasticity modeling (what-if is explicitly model sensitivity analysis).
- Commercial deployment on proprietary Nike data (validated strictly on public H&M academic/non-commercial data).
- Real-time sub-second transaction streaming in v1 (weekly batch scoring is the primary path; streaming feature updates are a stretch goal).

---

## 2. High-Level Architecture

```text
H&M CSVs (Kaggle)
   │
   ▼
[pipelines: DuckDB + LightGBM + MLflow] ──► Parquet lake (raw / curated / features)
   │                                              │
   │ weekly scoring job                           ▼
   ├────────► Kafka (heatcheck.flags.v1)    [ml-service: FastAPI /score /explain /whatif]
   │                │                             ▲
   │                ▼                             │ REST (timeout, retry, circuit breaker)
   │         [core-api: Java 21 / Spring Boot] ───┘
   │           ├── PostgreSQL 16 (families, weekly_scores, reasons, flags, simulations, audit_log)
   │           ├── Redis 7 (watchlist cache, sliding-window rate limiter)
   │           └── LLM Provider (via LlmClient port, SSE stream)
   │                │
   │                ▼
   └────────► [web: React 18 + TypeScript Dashboard]

Cross-cutting: OpenTelemetry Collector → Prometheus, Grafana, Loki; GitHub Actions CI
```

---

## 3. Data Flow

1. **Offline Ingestion (Phase 0):** `heatcheck_ml.ingest` reads raw H&M CSVs via DuckDB and writes typed, partitioned Parquet files (`transactions` partitioned by `year_month`, plus `articles.parquet` and `customers.parquet`) and a JSON profiling report.
2. **Labeling & Feature Engineering (Phase 1):** Weekly ISO-week aggregation into `family_week(family_id, week_start, ...)`, like-for-like price index `PI(f, w)`, markdown-onset labels, and strictly point-in-time features verified by automated leakage tests.
3. **Training & Backtesting (Phase 2):** Rolling-origin expanding window backtest with purged gap $\ge N$ weeks; models logged and registered in MLflow; `metrics/baseline.json` committed for CI regression gating.
4. **Online Serving & Batch Scoring (Phases 3–4):** Weekly scoring job scores eligible families via `ml-service` and publishes `FlagRaised` events to `heatcheck.flags.v1` keyed by `family_id`. `core-api`'s idempotent consumer persists scores, reasons, and flags into PostgreSQL and invalidates hot Redis cache keys.
5. **Interactive Exploration & Agent (Phases 4–6):** Planners query the watchlist, inspect SHAP waterfalls, run idempotent what-if simulations, and ask natural-language questions over SSE backed by grounded tool calls.

---

## 4. Capacity & Performance Estimates

- **Raw dataset scale (measured in Phase 0):** `31,788,324` transactions (`2018-09-20` to `2020-09-22`), `105,542` articles across `47,224` product families (`product_code`), `1,371,980` customers.
- **Weekly family-week table size (measured in Phase 1):** `1,210,518` total `(family_id, week_start)` rows; `367,910` eligible `N=4` training/evaluation rows (`16,936` channel-controlled, market-adjusted onsets with `>= 8` weeks history; `11.14%` positive rate at `0.85/0.90` thresholds).
- **Target SLOs (to be validated in Phase 7):**
  - Watchlist read (`GET /v1/families`): p95 < 200 ms.
  - Single-family scoring (`ml-service /score`): p95 < 150 ms locally (Phase 3).
  - Core API sustained throughput & bottleneck analysis: `TBD (measure in Phase 7 with k6 + JFR)`.
- **PostgreSQL watchlist query plan (`EXPLAIN (ANALYZE, BUFFERS)`, measured in Phase 4b on Postgres 16 Testcontainers during the local real-data run over 6 backfilled real H&M weeks `2020-04-20` through `2020-05-25` = `22,503` rows in `weekly_scores_2020`, `6,279` rows in `families`; CI runs the same test using a 21,000-row synthetic fallback because `data/scores/` is gitignored):**
  - Query: `WHERE ws.week_start = '2020-05-25' AND ws.model_version = 'lgbm-oof-sigmoid-v2' AND ws.calibrated_prob >= 0.15 ORDER BY ws.rank ASC LIMIT 50 OFFSET 0`.
  - **With covering index `idx_weekly_scores_watchlist (week_start, model_version, rank) INCLUDE (family_id, raw_score, calibrated_prob, is_flagged)`:**
    - Plan: `Limit -> Nested Loop Left Join -> Nested Loop -> Index Only Scan using weekly_scores_2020_week_start_model_version_rank_family_id__idx` (zero `Sort`, `weekly_scores_2020` `Buffers: shared hit=6`, `families` `shared hit=150`, `flags` `shared hit=1`, **total `Buffers: shared hit=157`**).
    - **Execution Time:** `0.276 ms` (Planning Time: `2.117 ms`).
  - **Without `idx_weekly_scores_watchlist`:**
    - Plan: `Limit -> Sort (top-N heapsort, 36kB) -> Hash Left Join -> Hash Join -> Seq Scan on weekly_scores_2020` (`Rows Removed by Filter: 19,669`, `weekly_scores_2020` `Buffers: shared hit=256`, `families` `shared hit=47`, `flags` `shared hit=1`, **total `Buffers: shared hit=307`**).
    - **Execution Time:** `3.776 ms` (Planning Time: `1.894 ms`) — **13.7× slower** than the covering index scan.
  - **Caveats:**
    - `weekly_scores` partitions are **yearly** (`weekly_scores_2018`, `weekly_scores_2019`, `weekly_scores_2020`, `weekly_scores_default`), so all 6 backfilled weeks sit inside `weekly_scores_2020`; **no weekly partition-pruning benefit is claimed** for queries within 2020 (speedup comes from the covering composite index).
    - Because the serving model `lgbm-oof-sigmoid-v2` was trained on weeks `<= 2020-04-20` (with label window cutoff `2020-05-25`), any scored week `<= 2020-04-20` (specifically `2020-04-20` in the 6-week backfill) is **in-sample** for that model and must not be used for out-of-sample evaluation.

---

## 5. Consistency, Availability & CAP Trade-Offs

| Dependency Outage | System Behavior | Trade-off |
|---|---|---|
| **Redpanda / Kafka down** | Read paths (`GET /v1/families`, `/explanation`) stay fully available from PostgreSQL/Redis. Weekly scoring job retries or buffers; new flags are delayed until broker recovery. | Prioritizes read availability (AP for serving) over immediate freshness of new weekly batches. |
| **`ml-service` down or slow** | Resilience4j timeout + bounded retry + circuit breaker trips. Watchlist and stored explanations continue serving last persisted scores marked `stale=true`; live `/v1/simulations` returns 503 RFC 9457 `problem+json`. | Graceful degradation for reads; fail-fast for live counterfactual compute. |
| **Redis down** | Cache misses fall through to PostgreSQL; rate limiter fails over or falls back to local token bucket (configurable). | Slightly higher DB load; preserves availability. |
| **PostgreSQL down** | Writes and uncached reads return 503; Kafka consumer pauses/retries without committing offsets, preserving at-least-once guarantees. | Strong consistency (CP) for system-of-record flag state and audit logs. |

---

## 6. Failure Modes & Mitigations

- **Duplicate Kafka deliveries:** Mitigated via idempotent consumer deduplication key `(family_id, week_start, model_version)` and DB unique constraint.
- **Poison-pill messages:** Bounded retries with backoff, then routed to `heatcheck.flags.v1.dlt` with alert.
- **Data / temporal leakage in ML:** Mitigated via automated point-in-time truncation tests in CI (Phase 1).
- **LLM hallucinated numbers or prompt injection:** Mitigated via numeric-grounding verifier against tool outputs, control-character sanitization, role-based read-only tool allowlist, and 40+ case CI eval gate (Phase 5).

---

## 7. Alternatives Rejected

See [docs/adr/](adr/) for full trade-off records:
- Python-only backend (ADR-0001)
- Polyrepo / layered monolith (ADR-0002)
- Direct HTTP batch ingestion instead of Kafka/Redpanda (ADR-0003)
- DynamoDB from Day 1 instead of PostgreSQL (ADR-0004)
- Deep learning / uncalibrated black-box models instead of LightGBM + SHAP (ADR-0005)
- Hard-coded commercial LLM SDK (ADR-0006)
- Git LFS for raw data (ADR-0007)
