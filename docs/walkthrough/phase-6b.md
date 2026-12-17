# Phase 6b Walkthrough — Global `AgentDrawer` UI

## What Was Built and Why

Phase 6b was intentionally gated on real Phase 5c live evaluation results (`eval-test-v1`, published in `docs/evaluation-report.md`). With live agent quality, latency, and grounding behavior measured honestly, Phase 6b ships the global planner chat drawer in the React dashboard:

1. **SSE Streaming Client ([web/src/api/agentClient.ts](../../web/src/api/agentClient.ts)):**
   - Uses `fetch()` `ReadableStream` (not `EventSource`, which cannot send `POST` + `Authorization: Bearer`) fed incrementally into the tested `AgentSseParser` (`web/src/api/sse.ts`).
   - Sends W3C `traceparent` so browser → `core-api` → `ml-service` → LLM calls share one trace ID.
   - Enforces ADR-0022 client history hygiene: sends only `user`-authored prior turns (capped at 6 turns, 1,000 chars per question) and supports `AbortController` cancellation.
   - Maps HTTP `429` (`Retry-After`), `401`/`403`, and SSE `error` frames into structured error events.

2. **Global `AgentDrawer` ([web/src/components/AgentDrawer.tsx](../../web/src/components/AgentDrawer.tsx)) & `Layout` Wiring:**
   - Accessible from the header (**"Ask Agent"** `PillButton`) on every authenticated page (`role="dialog"`, `aria-modal="true"`, `Escape` closes and cancels any in-flight request).
   - Displays live `tool_call` / `tool_result` progress while `core-api` buffers and verifies the candidate answer, then renders:
     - **`✓ VERIFIED`** (`--success`) or **`▲ UNVERIFIED`** (`--warn`, with explicit list of unverified numbers) badges (icon + label, never color alone).
     - Expandable **`<details>` Tool Trace** showing exact tool names, arguments, and summaries.
     - Plain-text rendering (`white-space: pre-wrap`, zero `dangerouslySetInnerHTML`) so untrusted catalog/model strings can never execute HTML/XSS.

3. **Tests First (TDD) & E2E Accessibility:**
   - Added 6 Vitest + React Testing Library tests in [web/src/test/agentDrawer.test.tsx](../../web/src/test/agentDrawer.test.tsx) covering dialog/Escape, SSE streaming + tool trace + `VERIFIED`, `UNVERIFIED` warning, `<script>` XSS literal rendering, `AbortController` cancellation, and SSE error alerts.
   - Extended [web/e2e/heatcheck.spec.ts](../../web/e2e/heatcheck.spec.ts) to open `AgentDrawer` on Watchlist, run `@axe-core/playwright` (`0` serious/critical WCAG 2.2 AA violations), and close via `Escape`.
