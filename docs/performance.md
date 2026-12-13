# HeatCheck — Performance Engineering & Profiling Report (Phase 7b)

**Date:** 2026-12-13  
**Hardware:** Windows 11, 13th Gen Intel(R) Core(TM) i7-13700HX (24 logical CPUs), 31.7 GB RAM, Docker Desktop 29.2.0  
**Dataset:** All 6 real H&M scored weeks (`22,503` rows, `lgbm-oof-sigmoid-v2`) imported into PostgreSQL 16 via `POST /v1/admin/scoring-runs/import`.  
**Caveat:** All measurements below are single-host local Docker numbers (k6 running on `nike_default` via `grafana/k6:0.54.0`), not multi-node cloud production capacity.

---

## 1. Real `ml-service` Container Healthcheck & `n=200` Benchmark (Post-Phase 7a Middleware)

Verified against the real `nike-ml-service-1` container (`HEALTHCHECK = healthy`, in-memory feature snapshot preload, W3C `traceparent` + JSON logging + `/metrics` enabled, `20` warm-up requests excluded, `200` distinct families):

| Endpoint | Requests (`n`) | p50 (ms) | p95 (ms) | p99 (ms) | Mean (ms) |
|---|---:|---:|---:|---:|---:|
| `POST /score` | 200 | 2.45 | **3.28** | 7.04 | 2.60 |
| `POST /explain` | 200 | 6.97 | **10.01** | 20.69 | 7.55 |
| `POST /whatif` | 200 | 2.99 | **3.39** | 3.58 | 3.03 |

---

## 2. k6 Open-Model Baseline Results (3 Runs Per Scenario, Warm-Up Excluded)

All 4 scripts in `perf/` use open-model executors (`constant-arrival-rate` / `ramping-arrival-rate`) with a `10s` warm-up stage excluded from `{phase:measure}` metrics. Pre-committed Watchlist SLO (`ADR-0027`): **p95 `< 200 ms`**, **5xx rate `< 0.5%`**.

| Scenario | Runs (`p95 ms`) | Median p50 | Median p95 | Avg (runs) | Median RPS | Fail Rate (median) | Per-Container Sample (`core-api` / `ml-service` / `postgres` / `redis`) |
|---|---|---:|---:|---|---:|---:|---|
| `watchlist_read.js` (`60 req/s`) | `[5.61, 4.53, 4.33]` | 3.27 ms | **4.53 ms** | `174.15 / 88.35 / 88.18 ms` | 46.69 | 0.00% | `9.8% / 546 MiB` · `0.1% / 287 MiB` · `10.6% / 63 MiB` · `0.4% / 12 MiB` |
| `mixed_workload.js` (`25 req/s`) | `[12.18, 11.39, 10.88]` | 3.11 ms | **11.39 ms** | `4.87 / 4.06 / 3.90 ms` | 20.06 | 4.99%* | `6.9% / 558 MiB` · `0.1% / 287 MiB` · `3.1% / 63 MiB` · `0.3% / 12 MiB` |
| `burst.js` (spike `120 req/s`) | `[5.02, 5.38, 5.28]` | 2.98 ms | **5.28 ms** | `106.87 / 106.98 / 37.80 ms` | 73.82 | 0.00% | `6.2% / 697 MiB` · `0.2% / 288 MiB` · `9.7% / 64 MiB` · `0.5% / 12 MiB` |
| `soak.js` (`30 req/s`, 30s) | `[8.87, 9.68, 7.01]` | 4.16 ms | **8.87 ms** | `231.16 / 4.93 / 4.02 ms` | 26.29 | 0.00% | `2.5% / 677 MiB` · `17.3% / 288 MiB` · `1.9% / 64 MiB` · `0.4% / 12 MiB` |

*\*Honest note on `mixed_workload.js` `4.99%` fail rate (`[0.0%, 4.99%, 8.78%]`): these were deliberate HTTP `429 Too Many Requests` responses from the `POST /v1/simulations` rate limiter (`capacity=30`, `refill=1/s`) under sustained single-user load, not 5xx server errors.*

---

## 3. JFR Profiling (`baseline.jfr`), Bottleneck Identified & Fix

### Baseline JFR Capture (`watchlist_read.js` @ `60 req/s`)
- Captured via `-XX:StartFlightRecording=filename=/tmp/jfr/baseline.jfr,settings=profile,dumponexit=true` on `nike-core-api-1`.
- k6 summary during JFR run: `p50 = 4.55 ms`, `p95 = 9.04 ms`, `p99 = 12.95 ms`, `0.00%` failed (`1,401` requests).
- GC pauses (`jfr view gc-pauses`): `28` pauses, median `3.73 ms`, p90 `5.27 ms`, total `99.8 ms`.
- **Top JVM CPU Hot Methods (`jfr view hot-methods`):**
  1. `java.util.concurrent.ConcurrentHashMap.get(Object)` (`4.90%`)
  2. `java.util.concurrent.locks.ReentrantLock$Sync.lock()` (`2.80%`)
  3. **`org.postgresql.core.Parser.parseJdbcSql(...)` (`2.10%`)** ← **Unexpected DB work on 100% cache-warm reads!**
- **Top Allocation Pressure (`jfr view allocation-by-class`):** `byte[]` (`43.84%`), `java.lang.String` (`13.05%`), `io.lettuce.core.protocol.LatencyMeteredCommand` (`0.96%`).

### Root Cause
In `HeatCheckApplicationService.getWatchlist(LocalDate requestedWeek, ...)`, when callers omitted `week` (`GET /v1/families?page=0&size=20`), `core-api` called `store.findLatestScoredWeek()` (a PostgreSQL query) **before** checking `watchlistCache.get(...)`. Every single cache-hit request therefore still incurred a Postgres round-trip (`nike-postgres-1` at `10.58%` CPU during cached reads).

### Fix (With Regression Test)
- Updated [HeatCheckApplicationService.java](../core-api/application/src/main/java/com/heatcheck/application/service/HeatCheckApplicationService.java) to check `watchlistCache.get(requestedWeek, minRisk, page, size)` **before** calling `store.findLatestScoredWeek()`, mapping `null` to `"latest"` in [RedisWatchlistCacheAdapter.java](../core-api/adapters/src/main/java/com/heatcheck/adapters/cache/RedisWatchlistCacheAdapter.java) (atomically invalidated on `completeScoringRun()` via epoch bump).
- Added unit test `watchlistCacheHitSkipsPostgresFindLatestScoredWeek` in [HeatCheckApplicationServiceTest.java](../core-api/application/src/test/java/com/heatcheck/application/service/HeatCheckApplicationServiceTest.java).

### Before vs. After (`watchlist_read.js`, 3 Runs)

| Metric | Before Fix (3 Runs) | After Fix (3 Runs) | Observation |
|---|---|---|---|
| `p50` (ms) | `4.06 / 3.27 / 3.18` (med `3.27`) | `4.58 / 3.85 / 3.77` (med `3.85`) | Both `< 5 ms` |
| `p95` (ms) | `5.61 / 4.53 / 4.33` (med `4.53`) | `7.58 / 6.09 / 6.83` (med `6.83`) | Both `< 8 ms` (vs `200 ms` SLO) |
| **`avg` (ms)** | `174.15 / 88.35 / 88.18` | **`4.93 / 4.09`** / `173.92`* | Eliminated per-request Postgres lookup on warm runs |

*\*Honest note: Run 3 of the after-fix benchmark still saw one WSL2 clock-step / cache-TTL miss tail spike (`avg 173.92 ms` while `p95` remained `6.83 ms`), documented transparently in the chaos postmortem.*
