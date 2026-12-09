# Phase 0 Walkthrough: Foundations

This walkthrough explains what was built in Phase 0, why each decision was made, and how to explain it clearly in an engineering interview.

---

## 1. What Was Built

1. **Monorepo & Operating Contract**
   - Initialized Git (`main` + feature branch `feat/phase-0-foundations`), `.gitignore` (explicitly excluding raw/derived data and `.env`), `.env.example`, `AGENTS.md`, `README.md`, `Makefile`, `scripts/task.ps1` (Windows PowerShell equivalent of `Makefile`), and `.github/pull_request_template.md`.
   - Included the non-affiliation disclaimer and honest limitations up front in `README.md`, with `TBD (measure in Phase N)` placeholders for every metric not yet measured.

2. **Architecture Decision Records (`docs/adr/0001–0007`) & Design Doc Outline (`docs/design-doc.md`)**
   - Documented the core architectural choices up front:
     - **Java 21 / Spring Boot core + thin Python ML service (ADR-0001):** Matches enterprise retail platform stacks while keeping DuckDB/LightGBM/SHAP in Python.
     - **Monorepo + Hexagonal Gradle multi-module layout (ADR-0002):** `domain` has zero framework dependencies so business rules stay pure and testable in milliseconds.
     - **Redpanda + at-least-once idempotent delivery (ADR-0003):** Decouples weekly scoring from `core-api` uptime with deduplication on `(family_id, week_start, model_version)`.
     - **PostgreSQL now, DynamoDB access pattern modeled for scale (ADR-0004):** ACID transactions and flexible watchlist filtering today, with a clear scaling threshold and GSI design if write throughput ever demands DynamoDB.
     - **LightGBM + SHAP + MLflow (ADR-0005), `LlmClient` port (ADR-0006), DVC (ADR-0007).**

3. **Buildable, Lintable Service Skeletons + Infra + CI**
   - `core-api/`: Gradle 8.10.2 multi-module (`domain`, `application`, `adapters`) targeting Java 21 bytecode with Spotless (`google-java-format`, Unix line endings) and JUnit 5.
   - `web/`: React 18 + TypeScript (strict) + Vite + ESLint + Prettier + Vitest.
   - `pipelines/` & `ml-service/`: Python packages with `ruff`, `mypy --strict`, and `pytest`.
   - `docker-compose.yml`: Local stack skeleton for PostgreSQL 16, Redis 7, Redpanda, MLflow, OpenTelemetry Collector, Prometheus, Loki, and Grafana (validated with `docker compose config`).
   - `.github/workflows/ci.yml`: Three parallel jobs (`python`, `java`, `web`) enforcing lint, formatting, typechecking, and tests.

4. **Test-Driven DuckDB Ingest & Profiling Pipeline (`pipelines/src/heatcheck_ml/ingest.py`)**
   - Written tests-first (`pipelines/tests/test_ingest.py`) using synthetic H&M CSV fixtures before implementing `ingest.py`.
   - Uses DuckDB to convert raw CSVs into typed Parquet:
     - `transactions/` partitioned by `year_month` (Hive partitioning) for fast time-window scans in Phase 1.
     - `articles.parquet` and `customers.parquet` with explicit `VARCHAR` typing on `article_id` and `product_code` so leading zeros (e.g., `0706016001`) are never silently corrupted into integers.
   - Re-running ingest is idempotent (replaces the `transactions/` partition tree cleanly without duplicating rows).
   - Generates `profile.json` reporting row counts, `t_dat` date range, distinct families/variants, and per-column null rates.
   - Wired into DVC (`pipelines/dvc.yaml`, `ingest` stage) and documented in `docs/data-card.md`.

---

## 2. Interview Talking Points from Phase 0

- **"Why DuckDB + Parquet instead of loading CSVs with pandas?"**
  - `transactions_train.csv` has ~31M rows (~3.5 GB). DuckDB streams and partitions CSV → Parquet out-of-core in seconds using columnar compression, and preserves exact schemas (`VARCHAR` IDs, `DATE` timestamps) so downstream stages don't repeat CSV parsing overhead.
- **"Why a subtle bug check for leading zeros?"**
  - H&M `article_id` and `product_code` values are zero-padded strings (`0706016001`). Auto-type inference often reads them as `BIGINT`, breaking string joins or UI display. We locked explicit `VARCHAR` types in SQL and asserted leading-zero preservation in unit tests.
- **"Why write ADRs and CI lint gates before modeling?"**
  - It establishes guardrails early: formatting, static typing, and test execution are automated from commit #1, and architectural trade-offs (like Postgres vs. DynamoDB or Java vs. Python) are explicit rather than accidental.

---

## 3. Running Real H&M Ingest Locally

Once you set `KAGGLE_USERNAME` and `KAGGLE_KEY` in your environment (or place `~/.kaggle/kaggle.json`), run:

```powershell
./scripts/task.ps1 data
# or on macOS/Linux: make data
```

Then copy the measured numbers from `data/curated/profile.json` into `docs/data-card.md`.
