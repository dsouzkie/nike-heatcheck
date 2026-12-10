# ADR-0026: OpenAPI TypeScript Contract Drift Gate, SSE Parser & XSS-Safe Rendering

Status: Accepted

## Context
`web/` consumes `core-api`'s versioned REST endpoints (`/v1/*`) and (in Phase 6b) the `/v1/agent/chat` SSE stream. Contract drift between Java DTOs and TypeScript types, unsafe HTML rendering of untrusted catalog names/SHAP strings, or aggressive client retries on `422`/`429` responses can cause silent bugs.

## Decision
1. **Two-Stage OpenAPI Contract Gate in CI:**
   - `core-api` exports `core-api/openapi.json` from Springdoc `/v3/api-docs`; CI verifies the committed `core-api/openapi.json` matches what `core-api` generates.
   - `web` generates `web/src/api/generated.ts` via `openapi-typescript ../core-api/openapi.json -o src/api/generated.ts`; CI runs `npm run gen:api` and fails if `git diff --exit-code web/src/api/generated.ts` is non-empty.
2. **Hand-Typed SSE Parser (`web/src/api/sse.ts`):**
   - Typed against ADR-0022 (`schema_version: "1.0"`, `start`, `tool_call`, `tool_result`, `token`, `final`, `error` with all 7 ADR-0022 error codes, `done`) and unit-tested for split chunks, CRLF (`\r\n`), multi-line `data:`, unknown events ignored, and unknown `schema_version` → error. (`AgentDrawer` UI remains deferred to Phase 6b pending live Phase 5c results.)
3. **TanStack Query Retry & Rate-Limit Policy:**
   - Never retry HTTP `401`, `403`, `422`, or `429`. Respect `Retry-After` headers on `429` responses and surface clear inline banners.
4. **XSS-Safe Rendering (No `DOMPurify` Until Phase 6b):**
   - All untrusted strings (family names, SHAP reasons, disposition notes) are rendered strictly as React text nodes (zero `dangerouslySetInnerHTML`), verified by a component test injecting `<script>` and prompt-injection text. `DOMPurify` is deferred until Phase 6b if markdown rendering is introduced in `AgentDrawer`.

## Alternatives Considered
- **Hand-maintained REST TypeScript interfaces:** Drift silently whenever Java records change.
- **Installing `DOMPurify` in Phase 6a:** Unused dependency when all Phase 6a text is rendered via React text escaping.

## Consequences
- **Positive:** Compile-time contract safety between Java 21 and TypeScript; zero retry storms on 422/429; minimal dependency surface.
- **Negative:** Any REST DTO change in `core-api` requires re-running OpenAPI export + `npm run gen:api`.
