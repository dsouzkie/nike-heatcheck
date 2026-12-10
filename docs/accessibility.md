# HeatCheck — Accessibility Audit & Manual Keyboard Checklist

**Standard:** WCAG 2.2 Level AA  
**Scope:** Phase 6a / 6c (all pages except `AgentDrawer`, which is deferred to Phase 6b).

---

## 1. Automated Axe-Core Audit (Playwright)

Run via `@axe-core/playwright` (`tags: wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa`) in [web/e2e/heatcheck.spec.ts](../web/e2e/heatcheck.spec.ts) on every Phase 6a route:
- `/login`
- `/` (Watchlist)
- `/families/0828047` (Family Detail + RiskTimeline + ShapWaterfall + WhatIfPanel)
- `/model` (Model Health)
- `/case-study` (Case Study)
- `/about` (About & Limitations)

**Policy:** CI fails on any `serious` or `critical` violation.

**Measured result (Phase 6c, 2026-12-10 against `docker compose --profile demo`):**
- *Scope note:* The demo/CI E2E stack uses `demo-ml-stub` (not the real LightGBM `ml-service`); the E2E HTTP `422` test proves `core-api` + UI error handling only, not real `ml-service` inference.
- Initial run caught **1 serious violation** (`color-contrast` on `.hc-footer`: `--mute: #757575` on `--surface-2: #F5F5F5` = `4.22:1` < `4.5:1`).
- **Fix:** Darkened `--mute` to `#595959` (`6.41:1` on `#F5F5F5`, `7.00:1` on `#FFFFFF`) and `--sale` / `--danger` to `#C80000` (`5.86:1` on `#FFFFFF`, `5.37:1` on `#F5F5F5`) in [web/src/styles/tokens.css](../web/src/styles/tokens.css) (recorded in [ADR-0025](adr/0025-frontend-design-tokens-and-dev-auth.md)).
- **Post-fix result:** **0 serious / 0 critical violations** across all 6 routes (`/login`, `/`, `/families/0828047`, `/model`, `/case-study`, `/about`), plus explicit 375px Playwright assertion confirming high-risk rows signal via `▲` icon + `HIGH RISK` text label (not color alone).

---

## 2. Lighthouse Audit (Production Nginx Build — 3 Runs Per Route, Median Reported)

- **Machine:** Windows 11, 13th Gen Intel(R) Core(TM) i7-13700HX, 31.7 GB RAM
- **Lighthouse version:** `12.8.2`
- **Preset:** Default mobile (`Moto G Power`, simulated 4G throttling)
- **Delta note (`68 -> 97` on `/login` and `/about`):** The jump from `68` (initial single run before changes, `202.7 kB` gzip main JS) to `97` (median of 3 runs, `77.3 kB` gzip main JS) is specifically due to **Nginx `gzip` + route-level `React.lazy` code-splitting** (moving Recharts out of the initial bundle), not general runtime optimization.

### Public Routes (Full Navigation Mode — 3 Runs Each)

| Route | Performance (median [runs]) | Accessibility (median [runs]) | Best Practices | SEO |
|---|---:|---:|---:|---:|
| `/login` | **97** `[98, 97, 97]` | **100** `[100, 100, 100]` | 100 | 91 |
| `/about` | **97** `[97, 97, 97]` | **100** `[100, 100, 100]` | 100 | 91 |

### Authenticated SPA Routes (Lighthouse User Flow `timespan` + `snapshot` — 3 Runs Each)

*(Because the dev JWT is strictly in-memory per ADR-0025, hard reload logs out to `/login`. Authenticated routes are therefore measured via Lighthouse User Flows after sign-in: `timespan` across the SPA route transition for Performance/TBT/CLS and `snapshot` on the rendered DOM for Accessibility/Best Practices.)*

| Route | Timespan Perf (median [runs]) | Median TBT | Median CLS | Snapshot Accessibility (median [runs]) | Best Practices |
|---|---:|---:|---:|---:|---:|
| `/` (Watchlist) | **85** `[97, 84, 85]` | 352 ms | 0.0432 | **100** `[100, 100, 100]` | 100 |
| `/families/0828047` (Family Detail) | **100** `[100, 100, 100]` | 0 ms | 0.0000 | **96** `[96, 96, 96]` | 100 |
| `/model` (Model Health) | **100** `[100, 100, 100]` | 0 ms | 0.0000 | **96** `[96, 96, 96]` | 100 |

*(Honest note: Accessibility meets `>= 95` on all 5 audited routes (`96–100`). Full-load public routes and Family Detail / Model Health transitions meet `>= 90` Performance (`97–100`), while the Watchlist post-login transition median is `85` (`[97, 84, 85]`, TBT `352 ms`) under simulated Moto G Power CPU throttling.)*

### Remaining Findings Investigation (Phase 7a Follow-Up)
- **Two `96` Accessibility scores (Family Detail & Model Health):** Caused by Lighthouse's `scrollable-region-focusable` audit on wide horizontal tables inside `.table-wrap` (`overflow-x: auto` without keyboard focusability). **Fixed** in `RiskTimeline.tsx`, `ModelHealthPage.tsx`, and `WatchlistPage.tsx` by adding `tabIndex={0}`, `role="region"`, and descriptive `aria-label` to every `.table-wrap`.
- **Open Watchlist TBT (`352 ms`, timespan Performance `85`):** Occurs during the post-login SPA transition (sign-in JWT decode → route swap → TanStack Query hydration → 20-row table + badge mount under Moto G Power 4× CPU throttling). **Documented as open** (not fixed in 7a; acceptable for an internal planner tool and tracked for future memoization/pagination tuning).

---

## 3. Manual Keyboard-Only & Screen-Reader Checklist (For Human Owner)

> **Status: NOT YET COMPLETED.** Automated axe checks catch ~30–50% of WCAG issues. Complete and check off each item below by hand before claiming full WCAG 2.2 AA compliance.

### Keyboard-Only Navigation (Unplug / Do Not Touch Mouse)
- [ ] **Focus order & visibility:** Tab from top of `/login`, `/`, `/families/:id`, `/model`, `/case-study`, and `/about`. Verify every interactive control (nav links, filters, pagination buttons, table links, timeline week buttons, sliders, exact numeric inputs, disposition controls) receives a clearly visible 2px focus ring (`:focus-visible`).
- [ ] **No keyboard traps:** Confirm `Tab` and `Shift+Tab` move freely through every page and never get stuck inside charts or form controls.
- [ ] **Login flow:** Complete sign-in on `/login` using only `Tab`, typing, and `Enter`, and confirm focus lands cleanly on Watchlist.
- [ ] **Watchlist controls:** Adjust the `Min 4-week risk` slider with Arrow keys (`←`/`→`), paginate with `Enter`/`Space` on Previous/Next, and open a Family Detail link with `Enter`.
- [ ] **Family Detail & What-If:** Select a week in the timeline table via keyboard (`Enter`), adjust a What-If slider with Arrow keys, type an out-of-bounds value (`9999`) in the exact numeric input to confirm the `422` alert is announced, and trigger `Reset` via keyboard.
- [ ] **Reflow at 375px & 200% zoom:** Verify no horizontal page-level overflow (tables scroll within `.table-wrap`) and no overlapping text at `375px` mobile width or `200%` browser zoom.

### Screen Reader Spot-Check (NVDA / VoiceOver)
- [ ] **Risk badges:** Confirm risk level is announced with text + horizon (`HIGH RISK: 42.0% model-estimated chance of markdown within 4 weeks`), not color alone.
- [ ] **Live regions:** Confirm What-If loading/results (`role="status"`) and `422`/`503`/`429` error banners (`role="alert"`) are announced without moving focus unexpectedly.
- [ ] **Charts:** Confirm every chart (`RiskTimeline`) has an accessible data table right below it that can be navigated cell-by-cell.
- [ ] **Reduced motion:** Enable OS "Reduce motion" (`prefers-reduced-motion: reduce`) and verify transitions disable cleanly.
