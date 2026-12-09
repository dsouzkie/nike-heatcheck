# ADR-0006: LLM Provider Abstraction Behind an Application Port

Status: Accepted

## Context
HeatCheck includes a planner-facing tool-calling AI agent (`POST /v1/agent/chat`) that answers questions about flagged families, runs what-if simulations, and reports model health. Hard-coding a single commercial LLM SDK into business logic would couple CI tests to external network calls, incur non-deterministic costs, and make provider changes painful.

## Decision
Define an `LlmClient` port interface in `core-api/application` supporting structured tool calling and token streaming. Provide:
1. A deterministic **fake/fixture adapter** (`LLM_PROVIDER=fake`) for unit tests, integration tests, and CI agent-eval gates.
2. A configurable **HTTP provider adapter** (OpenAI-compatible / Gemini API via environment variables `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`) for live interactive use and nightly/manual live evals.

## Alternatives Considered
- **Calling a provider SDK directly in controllers:** Faster to wire initially, but impossible to test deterministically in CI without brittle HTTP mocking.
- **Hosting a separate Python LangChain/LangGraph microservice:** Adds another network hop and heavy framework abstraction for a bounded 5-tool loop that fits cleanly in Java with explicit guardrails.

## Consequences
- **Positive:** Deterministic, zero-cost CI evaluation gate; easy provider swap; full visibility into prompt construction, token budgets, timeouts, and numeric-grounding guardrails.
- **Negative:** We own the small tool-calling loop and SSE serialization code (~150 lines) instead of delegating to a third-party agent framework.
- **Follow-ups:** Implement `LlmClient`, guardrails, and the 40+ case evaluation harness in Phase 5.
