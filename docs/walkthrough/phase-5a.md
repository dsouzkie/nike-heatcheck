# Phase 5a Walkthrough — Grounded AI Agent Core, Guardrails & SSE

## 1. What Was Built

Phase 5a implemented the full grounded agent loop, read-only tool layer, deterministic numeric & family-ID grounding verifier, hash-gated record/replay LLM adapter, live OpenAI `gpt-4o-mini` adapter, and versioned SSE endpoint — with all core logic kept in pure-Java `:application` (zero Spring/Jackson/vendor SDK dependencies, verified by ArchUnit and JaCoCo `>= 80%`):

1. **ADRs 0021–0024:**
   - [ADR-0021](file:///c:/Users/chris/Downloads/nike/docs/adr/0021-llm-client-provider-and-hash-gated-replay.md): `LlmClient` port, OpenAI `gpt-4o-mini-2024-07-18` (verified `$0.15/$0.60` per 1M input/output tokens as of `2026-12-10`), `temperature = 0.0`, `"estimated"` cost labels, per-request (`$0.05`) and nightly (`$1.00`) spend caps, and SHA-256 hash-gated `RecordReplayLlmClient`.
   - [ADR-0022](file:///c:/Users/chris/Downloads/nike/docs/adr/0022-agent-tools-loop-and-sse-contract.md): 5 read-only tools (horizon fixed at 4 weeks, `week` defaults to latest, `minRisk` on `calibrated_prob`, `raw_score_log_odds`, structured 422/stale errors), user-only client history (max 6 turns, max 1,000-char question), buffered-then-verified SSE contract (`schema_version: "1.0"`, `start`, `tool_call`, `tool_result`, `token`, `final`, `error`, `done`), and disconnect cancellation.
   - [ADR-0023](file:///c:/Users/chris/Downloads/nike/docs/adr/0023-grounding-verifier-disclaimers-and-injection-hygiene.md): Typed percent vs. bare numeric grounding (`"3%"` never matches `rank = 3`), thousands separators, Unicode minus, ranges, number words, list-length counts, family-ID grounding, server-appended disclosures in code (model version, uncertainty, what-if disclaimer, stale notice), and `<tool_data>` prompt-injection sanitization.
   - [ADR-0024](file:///c:/Users/chris/Downloads/nike/docs/adr/0024-agent-eval-harness-and-frozen-test-split.md): Phase 5b evaluation harness design (HTTP against `core-api` replay profile + seeded Postgres, claim-level checks, frozen `eval-test-v1` split, `--confirm-final` burn policy, Wilson CIs).

2. **Core `:application` Components:**
   - `NumericGroundingVerifier` & `PromptSanitizer`: strict separation of fraction fields (`P%` matches `v * 100` only) vs. bare fields, catches ungrounded numbers (e.g. `"3%"` vs `rank = 3`, injected `"0.00%"`) and ungrounded 7-digit family IDs, escapes control chars and `</tool_data>` tags inside family names and SHAP reason text.
   - `AgentToolExecutor`: 5 read-only tools emitting deterministic canonical JSON with zero timestamps/traceIds/latencies; rejects and logs unknown tool names.
   - `AgentOrchestrator`: max 5 iterations, token & estimated USD budget enforcement, single regeneration attempt on ungrounded claims, server-appended footers in code, and immediate loop cancellation on client disconnect.

3. **`:adapters` Components:**
   - `RecordReplayLlmClient`: canonical SHA-256 request hashing; fails immediately on prompt/tool-schema/model drift in `REPLAY` mode.
   - `OpenAiCompatibleLlmClient`: REST client with timeout, `temperature: 0.0`, pinned `returnedModelId`, and dated price calculation.
   - `AgentController` (`POST /v1/agent/chat`): JWT-authenticated, rate-limited (`agent:<caller>`), rejects non-user client history with HTTP 400, streams versioned SSE frames, and cancels the loop via `SseEmitter` completion/timeout/error hooks.
