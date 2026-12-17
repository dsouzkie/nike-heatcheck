# Phase 7b Walkthrough — k6 Load Testing, JFR Profiling, Real Chaos Engineering & IaC

## What We Built & Verified

### 1. Real `ml-service` Container Verification (`n=200`)
- Verified the updated Phase 7a `ml-service` container (`HEALTHCHECK = healthy`) against `200` distinct H&M families (`20` warm-up excluded):
  - `/score` p95 **`3.28 ms`** · `/explain` p95 **`10.01 ms`** · `/whatif` p95 **`3.39 ms`**.

### 2. k6 Open-Model Load Testing & JFR Profiling ([docs/performance.md](../performance.md))
- Authored 4 open-model k6 scripts (`constant-arrival-rate` / `ramping-arrival-rate`, warm-up excluded) in `perf/`: `watchlist_read.js`, `mixed_workload.js`, `burst.js`, and `soak.js`.
- Seeded all 6 real H&M scored weeks (`22,503` rows) into PostgreSQL 16 and ran **3 runs per scenario** with `docker stats` per-container CPU/memory captured.
- Captured a live Java Flight Recorder (`baseline.jfr`) profile of `core-api` under `watchlist_read.js` load:
  - **Bottleneck discovered:** `org.postgresql.core.Parser.parseJdbcSql` was `#3` in CPU samples (`nike-postgres-1` at `10.58%` CPU) during 100% cache-warm reads because `HeatCheckApplicationService.getWatchlist(null, ...)` called `store.findLatestScoredWeek()` before checking Redis.
  - **Fix + regression test:** Moved `watchlistCache.get(requestedWeek, ...)` ahead of `store.findLatestScoredWeek()` using a `"latest"` cache key invalidated via epoch bump on `completeScoringRun()`. Warm-run average latency dropped from `88.18–174.15 ms` to `4.09–4.93 ms`.

### 3. Chaos Engineering ([docs/postmortem-chaos-ml-outage.md](../postmortem-chaos-ml-outage.md))
- Pre-committed pass criteria before injecting failures.
- **Exercise A (Real `ml-service` outage):** Caught a genuine production bug on Run 1 — non-monotonic `Clock.systemUTC()` wedged the Resilience4j circuit breaker `OPEN` after a ~92s backward WSL2 wall-clock step. Fixed by using monotonic `CircuitBreaker.of(...)` (`System.nanoTime()`) in production and re-verified full `CLOSED -> OPEN -> HALF_OPEN -> CLOSED` recovery (`200 OK`, `stale: false`).
- **Exercise B (Real Redis outage):** `GET /v1/families` degraded cleanly to Postgres (`200 OK`, `21.2–24.6 ms`, `0%` 5xx) and Lettuce reconnected automatically once Redis restarted.

### 4. Helm / `kind` & AWS Reference Terraform (CI-Validated)
- **Helm (`deploy/helm/heatcheck/`) & `kind` (`deploy/kind/`):** Deployment/Service/ConfigMap/HPA manifests with non-root `securityContext`, `readOnlyRootFilesystem: true`, probes, and resource limits. Validated via `helm lint` and `helm template` in CI *(honestly noting `kind` was not run locally because `kind`/`helm` are not installed on this host)*.
- **Terraform (`deploy/terraform/`):** AWS reference architecture (VPC, private/public subnets, locked-down default SG, ECS Fargate for `core-api`/`ml-service`/`web`, encrypted Multi-AZ RDS Postgres 16, encrypted ElastiCache Redis 7, MSK/Redpanda note). Validated in CI via `terraform fmt -check`, `terraform validate`, `tflint --recursive`, and `trivy config --severity HIGH,CRITICAL` (**IaC validated, not deployed**).
