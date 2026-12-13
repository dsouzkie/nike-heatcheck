# Blameless Chaos Postmortem — Real `ml-service` & Redis Outages (Phase 7b)

**Date:** 2026-12-13  
**Environment:** Real local Docker Compose stack (`nike-core-api-1`, real `nike-ml-service-1` with `lgbm-oof-sigmoid-v2`, `nike-postgres-1`, `nike-redis-1`, `nike-redpanda-1`), seeded with `22,503` real H&M score rows.  
**Status:** Completed (Pass Criteria Locked Before Injection → Real Bug Caught on Run 1 → Fixed & Verified on Run 2).

---

## 1. Pre-Committed Pass Criteria (Locked Before Injection)

### Exercise A — Real `ml-service` Container Outage (`docker stop nike-ml-service-1`)
1. **Circuit breaker trips:** Resilience4j `ml-service` breaker transitions `CLOSED -> OPEN` within `<= 6` failed calls.
2. **Watchlist unaffected:** `GET /v1/families` continues returning `HTTP 200` (`0%` 5xx).
3. **Graceful explanation degradation:** `GET /v1/families/{id}/explanation` returns `HTTP 200` with `"stale": true` (`0%` 5xx).
4. **Fast failure on live What-If:** `POST /v1/simulations` returns `HTTP 503 application/problem+json` fast (`< 100 ms` once OPEN, no `500`s).
5. **Automatic recovery:** After `docker start nike-ml-service-1` + `waitDurationInOpenState` (`10s`), `POST /v1/simulations` returns `HTTP 200` and `GET /explanation` returns `"stale": false`.

### Exercise B — Redis Container Outage (`docker stop nike-redis-1`)
1. **Watchlist degrades to Postgres:** `GET /v1/families` continues returning `HTTP 200` (`0%` 5xx).
2. **Latency impact documented honestly** before, during, and after Redis outage.
3. **Automatic recovery:** After `docker start nike-redis-1`, caching resumes without restarting `core-api`.

---

## 2. Run 1 — Real Production Bug Caught by Chaos Testing

- **18:46:57Z:** Stopped `nike-ml-service-1`.
  - Simulation call 1 failed in `288.9 ms` (`503`, connection refused after retries); call 2 tripped breaker `OPEN` (`122.7 ms`); calls 3–8 failed fast in **`14.6–18.4 ms`** (`503 application/problem+json`, `"ml-service circuit breaker is OPEN for /whatif"`).
  - `GET /v1/families` returned `200 OK` (`17.4 ms`); `GET /v1/families/0828047/explanation` degraded to `200 OK` (`17.8 ms`) with `"stale": true`.
- **18:47:07Z:** Started `nike-ml-service-1` (`healthy`), waited `11s` past `waitDurationInOpenState = 10s`.
- **18:47:25Z (FAILURE ON CRITERION A.5):** `POST /v1/simulations` **still returned `503` (breaker wedged `OPEN`)**, even 60s later!
- **Root Cause (confirmed from `docker logs nike-core-api-1`):** Container logs showed a ~92-second backward WSL2 wall-clock step (`18:47:48.336Z -> 18:46:16.417Z`). Because `HttpMlServiceAdapter` passed non-monotonic `Clock.systemUTC()` (`currentTimestampFunction(c -> clock.millis(), MILLISECONDS)`) into `CircuitBreakerStateMachine`, the backward wall-clock jump pushed `now` behind `retryAfterWaitDuration`, wedging the circuit breaker `OPEN`.
- **Fix:** Updated [HttpMlServiceAdapter.java](../core-api/adapters/src/main/java/com/heatcheck/adapters/client/HttpMlServiceAdapter.java) so the production constructor uses `CircuitBreaker.of("ml-service", cbBuilder.build())` (Resilience4j's default monotonic `System.nanoTime()`, immune to NTP/WSL2 wall-clock steps), while keeping injected `Clock` strictly for deterministic unit tests.

---

## 3. Run 2 — Verified Results (Post-Fix)

### Exercise A — Real `ml-service` Container Outage (`PASS` on all 5 criteria)
- **Pre-outage:** Watchlist `200` (`17.2 ms`), Explanation `200` (`90.3 ms`, live SHAP), What-If `200` (`136.3 ms`).
- **During outage (`docker stop nike-ml-service-1`):**
  - What-If calls 2–8 failed fast with `503 application/problem+json` in **`18.3–20.5 ms`** (`"ml-service circuit breaker is OPEN for /whatif"`).
  - Watchlist: **`200 OK`** (`21.8 ms`).
  - Explanation: **`200 OK`** (`25.2 ms`, `"stale": true`).
- **Recovery (`docker start nike-ml-service-1` at `18:49:38Z`, probed at `18:49:56Z`):**
  - `after_sim_1`: **`200 OK` (`31.7 ms`)** (`OPEN -> HALF_OPEN` probe succeeded).
  - `after_sim_2`: **`200 OK` (`30.3 ms`)** (`HALF_OPEN -> CLOSED` transition completed).
  - `after_explain`: **`200 OK` (`331.0 ms`, live SHAP reasons, `"stale": false`)**.

### Exercise B — Real Redis Container Outage (`PASS` on all 3 criteria)
- **Pre-outage:** 3 Watchlist calls `200 OK` (`21.4–27.9 ms`).
- **During outage (`docker stop nike-redis-1` at `18:50:02Z`):** All 5 Watchlist calls returned **`200 OK` (`21.2–24.6 ms`)** via `RedisWatchlistCacheAdapter` Postgres fallback (`0%` 5xx).
- **Recovery (`docker start nike-redis-1` at `18:50:07Z`, healthy at `18:50:13Z`):** Lettuce `ReconnectionHandler` reconnected automatically without restarting `core-api`; all 3 post-recovery Watchlist calls returned **`200 OK` (`19.9–21.7 ms`)**.

---

## 4. Action Items
1. **Completed:** Switched production Resilience4j circuit breaker to monotonic `System.nanoTime()` (`HttpMlServiceAdapter.java`).
2. **Follow-up:** Keep `MlServiceCircuitBreakerOpen` alert (`alerts.yml`, `for: 1m`) so any real `ml-service` outage exceeding 1 minute pages on-call even while Watchlist and stale explanations degrade cleanly.
