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
- Initial run caught **1 serious violation** (`color-contrast` on `.hc-footer`: `--mute: #757575` on `--surface-2: #F5F5F5` = `4.22:1` < `4.5:1`).
- **Fix:** Darkened `--mute` to `#595959` (`6.4:1` on `#F5F5F5`, `7.0:1` on `#FFFFFF`) and `--sale` / `--danger` to `#C80000` (`5.6:1` on `#FFFFFF`) in [web/src/styles/tokens.css](../web/src/styles/tokens.css).
- **Post-fix result:** **0 serious / 0 critical violations** across all 6 routes (`/login`, `/`, `/families/0828047`, `/model`, `/case-study`, `/about`).

---

## 2. Lighthouse Audit (Production Nginx Build)

Run via `lighthouse` CLI against the production `web-demo` Nginx container (`http://localhost:3000`, headless Chromium):

| Route | Run | Performance | Accessibility | Best Practices | SEO | Main JS (gzip) |
|---|---|---:|---:|---:|---:|---:|
| `/login` | Before (eager Recharts, no gzip) | 68 | 100 | 100 | 82 | 202.7 kB |
| `/about` | Before (eager Recharts, no gzip) | 68 | 100 | 100 | 82 | 202.7 kB |
| `/login` | **After (`React.lazy` + Nginx gzip + `<meta description>`)** | **97** | **100** | **100** | **91** | **77.3 kB** |
| `/about` | **After (`React.lazy` + Nginx gzip + `<meta description>`)** | **97** | **100** | **100** | **91** | **77.3 kB** |

*(Target thresholds from spec: Performance `>= 90`, Accessibility `>= 95` — both met on the production build.)*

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
