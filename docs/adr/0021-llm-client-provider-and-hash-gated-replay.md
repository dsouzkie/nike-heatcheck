# ADR-0021: `LlmClient` Abstraction, Gemini Free-Tier Provider (OpenAI-Compatible), Cost Labels & Hash-Gated Record/Replay

Status: Accepted (Amended in Phase 5c for free-tier provider)

## Context
HeatCheck's AI agent must remain vendor-agnostic, testable without live API keys in CI, prevent silent fixture drift when prompts or tool schemas change, and support zero-cost live evaluation runs by the owner without sharing secrets with coding agents.

## Decision
1. **Pure-Java Port (`com.heatcheck.application.port.LlmClient`):**
   - Zero vendor SDK or Spring dependencies in `:application`.
   - Accepts `(model, temperature, systemPrompt, messages, toolSchemas, maxTokens)` and returns `LlmResponse(content, toolCalls, promptTokens, completionTokens, estimatedCostUsd, returnedModelId)`.
2. **Selected Live Provider — Google Gemini Free Tier via OpenAI-Compatible Endpoint (Fallback: Groq):**
   - `OpenAiCompatibleLlmClient` accepts arbitrary `LLM_BASE_URL` and `LLM_MODEL` via environment variables (verified against WireMock for both plain completions and `tool_calls`).
   - **Primary free-tier config:** `LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai`, `LLM_MODEL=gemini-2.5-flash` (or current free-tier Gemini model ID).
   - **Fallback free-tier config:** `LLM_BASE_URL=https://api.groq.com/openai/v1` (OpenAI-compatible).
   - Always sends `temperature: 0.0`, records the pinned `returnedModelId` per call, and **fails an evaluation run if `returnedModelId` changes mid-run**.
   - **Pricing config:** `input-usd-per-1m: 0.0`, `output-usd-per-1m: 0.0`, `tier: "estimated / free tier"`. Every cost figure in reports is labeled **`"estimated / free tier"`**.
   - **Free-tier data-use caveat:** Free-tier API endpoints may log or use prompts and responses for provider model/product improvement under free-tier terms. This is acceptable for HeatCheck because all catalog data comes from public H&M academic data with zero PII and zero proprietary Nike data. Any commercial or enterprise deployment must switch to a paid tier with zero-data-retention terms (a config-only change via `LLM_BASE_URL`/`LLM_MODEL`).
   - **Owner-managed secrets:** The coding agent never handles `LLM_API_KEY`; live evals are executed by the owner locally or on `main`-only nightly workflows.
3. **Three Implementations:**
   - `FakeLlmClient` (unit & MockMvc tests): deterministic scripted responses.
   - `RecordReplayLlmClient` (CI regression checks): keys fixtures by **`SHA-256(canonical_json(model, temperature, system_prompt, messages, tool_schemas))`**. Tool results contain zero timestamps, `traceId`s, or latencies so identical runs hash identically. In `replay` mode, any hash miss **fails immediately**.
   - `OpenAiCompatibleLlmClient` (live HTTP `RestClient` with explicit timeout).
4. **Honesty in Reporting:**
   - Replay-mode runs are strictly labeled **"regression check"** (and initial committed replay fixtures are explicitly marked **scripted**).
   - Live quality metrics are published **only from live runs**, with provider and `returnedModelId` in every report header, and explicitly noting that results are for that **free-tier model**, not a production model.

## Alternatives Considered
- **Paid OpenAI API from day one:** Unnecessary recurring spend for a portfolio project when an OpenAI-compatible free tier validates the exact same HTTP contract.
- **Vendor-specific SDKs (`google-genai`, `openai-java`):** Couples `:adapters` to one provider instead of allowing config-only switching between Gemini, Groq, and OpenAI.

## Consequences
- **Positive:** `$0` live evaluation; config-only switching between Gemini, Groq, and OpenAI; zero key handling by agents; deterministic hash-gated CI replay.
- **Negative:** Free-tier RPM limits require client-side throttling (`--rpm`), 429/5xx exponential-backoff retries, and `--resume` checkpointing in `agent-evals/run_eval.py`.
