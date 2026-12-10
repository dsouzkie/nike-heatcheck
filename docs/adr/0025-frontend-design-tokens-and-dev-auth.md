# ADR-0025: Frontend Design System, Server Pagination, Storybook Cut & Dev-Only Auth

Status: Accepted

## Context
HeatCheck's Phase 6a frontend (`web/`) needs a crisp, monochrome, Nike-inspired retail analytics UI without using any Nike trademarks, logos, or proprietary imagery, plus a safe local development login flow for testing `PLANNER`/`ADMIN` RBAC without deploying a full Identity Provider (IdP).

## Decision
1. **Monochrome Visual Tokens & Open Typography:**
   - CSS variables in `web/src/styles/tokens.css`: `--ink: #111111`, `--canvas: #FFFFFF`, `--surface-2: #F5F5F5`, `--hairline: #E5E5E5`, `--mute: #595959`, `--sale: #C80000`, `--danger: #C80000`, `--warn: #FCA600`, `--success: #007D48`, `--volt: #D8FF00` (used strictly on `--ink` dark surfaces).
   - **WCAG 2.2 AA contrast amendment (Phase 6c):** Axe-core caught that the initial spec tokens `--mute: #757575` on `--surface-2: #F5F5F5` yielded **`4.22:1`** (failing WCAG AA `4.5:1`), and `--sale: #FE0000` on `--canvas: #FFFFFF` yielded **`4.00:1`**. Both were darkened to meet WCAG 2.2 AA:
     - `--mute: #595959` on `#F5F5F5` = **`6.41:1`**; on `#FFFFFF` = **`7.00:1`**.
     - `--sale` / `--danger: #C80000` on `#FFFFFF` = **`5.86:1`**; on `#F5F5F5` = **`5.37:1`**.
   - Open self-hosted font substitutes via `@fontsource`: **Barlow Condensed ExtraBold (700/800)** for uppercase display titles and hero metrics, and **Inter (400/500/600)** for UI/body text.
   - Required non-affiliation disclaimer rendered in the persistent footer on every page.
2. **Server Pagination (No Virtualization) & Storybook Skipped:**
   - Watchlist tables use `core-api`'s server-side pagination (`page`, `size`, `totalElements`) directly; row virtualization is omitted to keep keyboard/screen-reader table semantics clean.
   - Storybook is skipped in Phase 6a (per spec cut order) in favor of MSW + Vitest + React Testing Library component/page tests.
3. **Dev-Only Auth (`POST /v1/dev/token`, Real IdP Out of Scope):**
   - A production IdP (Auth0/Cognito/Okta) is explicitly **out of scope** for this portfolio project.
   - `core-api` exposes `POST /v1/dev/token` strictly under `@Profile({"dev", "test"})` (returning HTTP `404` under `default` and `prod` profiles), issuing a short-lived (**15-minute**) HS256 JWT.
   - The React app stores the JWT **strictly in React memory** (never `localStorage`, `sessionStorage`, or cookies). Refreshing the browser logs the user out cleanly; `/login` redirects back to the previously visited route after sign-in.
   - The `ADMIN` role toggle in the mock login UI is hidden by default unless `VITE_ENABLE_ADMIN_LOGIN=true` is explicitly set.

## Alternatives Considered
- **Storing JWT in `localStorage`:** Vulnerable to XSS exfiltration; in-memory storage is safer for a portfolio demo.
- **Bundling Keycloak in `docker-compose`:** Adds heavy container startup overhead for a single-user portfolio demo.

## Consequences
- **Positive:** Clean WCAG-friendly table markup; zero leaked dev endpoints in prod; minimal local startup footprint.
- **Negative:** Browser refresh requires re-clicking dev login (documented visibly on `/login`).
