# ADR-0019: Rate Limiter LLD, JWT RBAC, RFC 9457 Errors, and Simulation Idempotency

Status: Accepted

## Context
`core-api` exposes planner and admin endpoints (`/v1/...`) that require role-based access control, abuse protection (especially on expensive `/v1/simulations` and Phase 5 `/v1/agent/chat` endpoints), consistent error payloads, and safe client retries for `POST /v1/simulations`.

## Decision
1. **Rate Limiter behind an application port (`com.heatcheck.application.port.RateLimiter`):**
   - Interface `RateLimitDecision tryConsume(String key)` returning `allowed`, `remaining`, and `retryAfterSeconds`.
   - Two implementations selectable via `heatcheck.rate-limit.backend=memory|redis`:
     - `InMemoryTokenBucketRateLimiter` (pure Java in `application`, injectable `java.time.Clock`, lock-free/synchronized per-key bucket, unit-tested for concurrency and refill timing).
     - `RedisSlidingWindowRateLimiter` (in `adapters`, atomic Lua script over Redis sorted sets for multi-instance consistency).
2. **Authentication & RBAC (Spring Security + HS256 JWT):**
   - Dev/portfolio JWT signed with `JWT_SECRET` from environment (`>= 32` chars), carrying `sub` and `role` (`PLANNER` or `ADMIN`).
   - `PLANNER` & `ADMIN`: read watchlist/details/explanations/metrics, run simulations, update flags.
   - `ADMIN` only: `POST /v1/admin/scoring-runs/import` and `POST /v1/admin/scoring-runs/{week}/complete`.
   - Public: `/actuator/health`, `/v3/api-docs/**`, `/swagger-ui/**`.
3. **Error format:** RFC 9457 `application/problem+json` via Spring's `ProblemDetail` in a centralized `@RestControllerAdvice`.
4. **Idempotency on `POST /v1/simulations` (`Idempotency-Key` header):**
   - Persist `(idempotency_key, request_hash, response_json)` where `request_hash` is SHA-256 of the canonicalized request body.
   - Same key + same `request_hash` → return stored `200 OK` response without re-calling `ml-service`.
   - Same key + **different** `request_hash` → return **`409 Conflict`** RFC 9457 `problem+json`.

## Alternatives Considered
- **Bucket4j / Resilience4j RateLimiter only:** Hides the core LLD algorithm; implementing `RateLimiter` directly behind a clean interface with both in-memory token bucket and Redis sliding window showcases clean LLD and concurrency testing.

## Consequences
- **Positive:** Clean hexagonal ports, deterministic clock-injectable unit tests, safe idempotent retries with payload-mismatch protection, and industry-standard RFC 9457 error responses.
- **Negative:** Symmetric HS256 JWT is intended for local/dev; production would swap to OIDC/JWKS (`issuer-uri`) via Spring Security configuration with zero domain changes.
