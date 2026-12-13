# Blameless Chaos Postmortem — Real `ml-service` & Redis Outages (Phase 7b)

Status: **Pre-Committed Pass Criteria Locked (Before Injection)**

---

## 1. Pre-Committed Pass Criteria (Written in Advance)

### Exercise A — Real `ml-service` Container Outage (`docker stop ml-service` under load)
1. **Circuit breaker trips:** Resilience4j `ml-service` circuit breaker transitions `CLOSED -> OPEN` within `<= 6` failed calls (`resilience4j_circuitbreaker_state{name="ml-service",state="open"} == 1` or confirmed via fail-fast `503`s).
2. **Watchlist unaffected:** `GET /v1/families` continues returning `HTTP 200` (`0%` 5xx).
3. **Graceful explanation degradation:** `GET /v1/families/{id}/explanation` returns `HTTP 200` with `"stale": true` (serving last stored scores/reasons from Postgres, `0%` 5xx).
4. **Fast failure on live What-If:** `POST /v1/simulations` returns `HTTP 503 application/problem+json` (no unhandled `500`s, no thread-pool exhaustion; p95 latency after breaker opens `< 100 ms`).
5. **Automatic recovery:** After `docker start ml-service` and `waitDurationInOpenState` (`10s`), live `POST /v1/simulations` returns `HTTP 200` and `GET /v1/families/{id}/explanation` returns `"stale": false`.

### Exercise B — Redis Container Outage (`docker stop redis` under load)
1. **Watchlist degrades to Postgres:** `GET /v1/families` continues returning `HTTP 200` (`0%` 5xx) via `RedisWatchlistCacheAdapter` cache-miss fallback.
2. **Latency impact documented honestly:** Measure p50/p95 before, during, and after Redis outage (including any Lettuce command timeout delay on cache GET/PUT).
3. **Automatic recovery:** After `docker start redis`, cache hits resume without restarting `core-api`.

---

## 2. Measured Execution Timeline & Results

`TBD (populated from live Phase 7b chaos runs)`
