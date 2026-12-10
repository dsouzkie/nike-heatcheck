# ADR-0021: `LlmClient` Abstraction, OpenAI `gpt-4o-mini` Provider, Cost Caps & Hash-Gated Record/Replay

Status: Accepted

## Context
HeatCheck's AI agent must remain testable without live API keys in CI, prevent silent fixture drift when prompts or tool schemas change, and bound real-money spend during interactive and nightly evaluation runs.

## Decision
1. **Pure-Java Port (`com.heatcheck.application.port.LlmClient`):**
   - Zero vendor SDK or Spring dependencies in `:application`.
   - Accepts `(model, temperature, systemPrompt, messages, toolSchemas, maxTokens)` and returns `LlmResponse(content, toolCalls, promptTokens, completionTokens, estimatedCostUsd, returnedModelId)`.
2. **Selected Live Provider — OpenAI `gpt-4o-mini` (verified against `openai.com` pricing on `2026-12-10`):**
   - Configured via `LLM_API_KEY`, `LLM_BASE_URL` (default `https://api.openai.com/v1`), and `LLM_MODEL` (default `gpt-4o-mini-2024-07-18`).
   - Always sends `temperature: 0.0` and logs the pinned `returnedModelId` from the API response.
   - Dated price configuration (`heatcheck.agent.pricing.as-of: 2026-12-10`, `input-usd-per-1m: 0.15`, `output-usd-per-1m: 0.60`). Every cost figure is explicitly labeled **`estimated`** (`estimatedCostUsd`).
   - Hard spend caps: `max-cost-usd-per-request: 0.05`, `max-tokens-per-request: 8000`, and `total-nightly-spend-cap-usd: 1.00` in the nightly workflow. `LLM_API_KEY` is restricted to `main` branch workflows only (never exposed to fork PRs).
3. **Three Implementations:**
   - `FakeLlmClient` (unit & MockMvc tests): deterministic scripted responses.
   - `RecordReplayLlmClient` (CI regression checks): keys fixtures by **`SHA-256(canonical_json(model, temperature, system_prompt, messages, tool_schemas))`**. All tool results fed to the model are stripped of nondeterministic fields (no timestamps, `traceId`s, or latencies) so identical runs hash identically. In `replay` mode, a hash miss **fails immediately** — forcing explicit re-recording on prompt/schema/model changes.
   - `OpenAiCompatibleLlmClient` (live HTTP `RestClient` with per-call timeout).
4. **Honesty in Reporting:**
   - Replay-mode runs are strictly labeled **"regression check"**. Agent quality metrics (tool accuracy, groundedness, refusal correctness, pass@3) are published **only from live runs** (`temperature: 0`, pinned `returnedModelId`).

## Alternatives Considered
- **Hard-coded OpenAI/Anthropic Java SDK:** Couples `:application` to vendor types and complicates deterministic replay.
- **Unkeyed sequential fixture playback:** Silently passes even when prompts or tool schemas drift.

## Consequences
- **Positive:** Zero vendor lock-in; deterministic CI regression checks; strict cost ceilings; honest separation of replay regression checks vs. live quality metrics.
- **Negative:** Prompt edits require an explicit fixture re-recording step for CI replay.
