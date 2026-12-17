# ADR-0022: Read-Only Tool Schemas, Bounded Agent Loop, Client History Policy & SSE Contract

Status: Accepted

## Context
Planners interact with HeatCheck's agent via `POST /v1/agent/chat` streamed over Server-Sent Events (SSE) to the Phase 6 React UI (`web`). We need a strict contract covering tool authorization, loop safety, client conversation history, disconnect cancellation, and buffered vs. provisional streaming.

## Decision
1. **5 Read-Only Tools (zero write tools in v1):**
   All tools invoke `HeatCheckApplicationService` / `ScoreStorePort` directly under the caller's authenticated JWT role (`PLANNER` or `ADMIN`).
   - `list_flagged_families(minRisk, limit, week?)`: horizon is fixed at **4 weeks** (`N = 4`); `week` defaults to latest scored week; `minRisk` filters on `calibrated_prob` (ordered by `rank ASC`). Exposes `raw_score_log_odds` (explicitly labeled log-odds, never a probability) alongside `calibrated_prob`.
   - `explain_flag(familyId, week?)`: `week` defaults to latest scored week; returns structured `stale: true` flag if served from fallback storage during an `ml-service` outage.
   - `run_whatif(familyId, week?, edits[])`: `week` defaults to latest scored week; returns structured error payload (`error_code: "OUT_OF_BOUNDS_422"` or `"ML_SERVICE_UNAVAILABLE"`) rather than throwing unhandled exceptions into the LLM loop.
   - `compare_families(ids[], week?)`: 2–5 families side-by-side for `week` (defaults to latest).
   - `get_model_metrics()`: active `model_version`, `latest_scored_week`, `drift_status`, and horizon (`4` weeks).
   - Tool results fed to the model contain **no timestamps, `traceId`s, or latency fields** so `RecordReplayLlmClient` hashes stay 100% deterministic.
   - Any unknown tool name requested by the LLM is rejected, logged with caller/trace context, and returned to the model as a structured `UNKNOWN_TOOL` error.
2. **Client History & Input Caps:**
   - The request body accepts `question` (max **1,000 chars**) and optional `history` containing **user turns only** (max **6 prior user turns**; assistant/system roles from the client are rejected with HTTP 400 to prevent client-side prompt/history spoofing).
3. **Loop Limits & Rate Limiting:**
   - Max **5** tool iterations per request; per-LLM-call timeout (`15s`); token cap (`8,000`) and estimated USD cap (`$0.05`).
   - `POST /v1/agent/chat` is rate-limited via `RateLimiter` under key `agent:<caller>` (returns HTTP `429` with `Retry-After` on limit exceeded).
4. **SSE Contract (`text/event-stream`, `schema_version: "1.0"`):**
   - **Buffered-then-verified delivery (not provisional unverified tokens):** Because `NumericGroundingVerifier` must verify the full candidate answer (and potentially regenerate once) before the planner trusts numbers, the server emits live `start`, `tool_call`, and `tool_result` progress events during the loop, buffers the candidate text for verification, then streams verified `token` chunks followed by `final` and `done`. This guarantees no unverified hallucinated numbers flash on screen.
   - **Event types** (every JSON payload includes `schema_version: "1.0"` and `traceId`):
     - `start` → `{"schema_version":"1.0","traceId":"...","model":"..."}`
     - `tool_call` → `{"schema_version":"1.0","traceId":"...","iteration":1,"tool":"...","arguments":{...}}`
     - `tool_result` → `{"schema_version":"1.0","traceId":"...","iteration":1,"tool":"...","ok":true,"summary":"..."}`
     - `token` → `{"schema_version":"1.0","traceId":"...","delta":"..."}`
     - `final` → `{"schema_version":"1.0","traceId":"...","answer":"...","verified":true,"unverifiedNumbers":[],"unverifiedFamilyIds":[],"modelVersion":"...","returnedModelId":"...","iterations":1,"totalTokens":500,"estimatedCostUsd":0.0002}`
     - `error` → `{"schema_version":"1.0","traceId":"...","code":"RATE_LIMITED|BUDGET_EXCEEDED|MAX_ITERATIONS|UPSTREAM_TIMEOUT|UPSTREAM_ERROR|CLIENT_DISCONNECTED|INVALID_REQUEST","message":"..."}`
     - `done` → `{"schema_version":"1.0","traceId":"..."}`
   - **Client transport & disconnect cancellation:** Because `POST /v1/agent/chat` sends a JSON body and `Authorization: Bearer` header, the Phase 6 UI uses `fetch()` streaming (`ReadableStream`), not `EventSource`. `SseEmitter.onCompletion`/`onTimeout`/`onError` sets an `AtomicBoolean cancelled` flag checked before every LLM and tool iteration so client disconnect cancels the loop immediately.

## Alternatives Considered
- **Provisional token streaming with retroactive redaction:** Flashes unverified numbers to planners before grounding runs.
- **Accepting full client-supplied `assistant` history:** Enables trivial prompt/context injection via forged assistant turns.

## Consequences
- **Positive:** Clean, versioned SSE contract for Phase 6; zero unverified number flashes; immediate loop cancellation on client disconnect; deterministic replay inputs.
- **Negative:** Slightly higher time-to-first-token (TTFT) while the final answer is verified (mitigated by immediate `start` / `tool_call` / `tool_result` progress frames).
