# Phase 8 Walkthrough — Polish, Packaging & Final Verification

## What Was Built and Why

Phase 8 closes out the portfolio packaging so a reviewer or interviewer can understand HeatCheck in 60 seconds on the first screen, trace every single metric back to a committed artifact, and spin up the working demo locally in under 10 minutes.

1. **README Traceability Tests First ([pipelines/tests/test_readme_and_docs.py](../../pipelines/tests/test_readme_and_docs.py)):**
   - Following TDD, we wrote 5 failing tests *before* editing docs:
     - Verifies the non-affiliation disclaimer appears on both the first screen and footer of `README.md`, with zero stale `TBD (measure in Phase 2/5/7)` placeholders.
     - Verifies every local markdown link in `README.md` resolves to a real file on disk.
     - Cross-checks hero numbers in `README.md` directly against `metrics/baseline.json` (`0.2783`, `0.2881`, `3.0`, `0.1805`, `0.0933`) and `docs/performance.md` (`4.53 ms`, `3.28 ms`).
     - Verifies `docs/adr/README.md` indexes all 29 ADRs (`0001`–`0029`).
     - Verifies `docs/interview-prep.md` covers all 8 rehearsal topics, includes honest resume bullets, and explicitly states Terraform IaC is `"validated, not deployed"`.

2. **README First-Screen Overhaul ([README.md](../../README.md)):**
   - Replaced all measured `TBD`s with a structured **Hero Results** table linking directly to committed reports (`metrics/baseline.json`, `docs/evaluation-report.md`, `docs/performance.md`, `docs/postmortem-chaos-ml-outage.md`, `docs/accessibility.md`, `metrics/drift_latest.json`, `docs/adr/0029-helm-kind-and-terraform-iac.md`).
   - Preserved complete honesty: v1 holdout `FAIL` is stated up front alongside post-hoc v2 validation lift; Terraform is labeled `validated, not deployed`; Phase 5c live agent evals and Phase 6b `AgentDrawer` are explicitly labeled `TBD (pending owner live Phase 5c run)`.
   - Embedded real visual evidence (`docs/figures/phase-2/pr_curves.png` and `docs/screens/watchlist-desktop.png`) and linked the full documentation index.

3. **ADR Audit & Index ([docs/adr/README.md](../adr/README.md)):**
   - Audited all 29 ADRs (`0001`–`0029`) and grouped them into 5 domain tables (Platform & Core, Data/Labeling/Modeling, ML Serving & Core API, AI Agent & Evals, Frontend/Observability/IaC).

4. **Interview Prep & Honest Resume Bullets ([docs/interview-prep.md](../interview-prep.md)):**
   - Authored concise, interview-ready walkthroughs for all 8 topics in Section 13 of the spec (2-minute pitch + upfront limitations, Java/Python split at Nike scale, 3-layer leakage prevention, CAP trade-offs, Rate Limiter LLD, JFR `Parser.parseJdbcSql` finding, blind verifier ordinal catch, and the STAR chaos postmortem story) plus strictly measured resume bullets.

5. **Clean Demo Quickstart Verification (`< 10 min` target):**
   - Timed a clean `docker compose --profile demo` bring-up + `scripts/seed_demo.py` + HTTP health/Watchlist smoke check to confirm the README quickstart works end-to-end well under 10 minutes.

## Remaining Owner-Gated Items (Explicitly Not Fabricated)
- **Phase 5c live agent evals:** Owner freezes `docs/agent-eval-criteria.md` and runs `agent-evals/run_eval.py` with their own free-tier API key.
- **Phase 6b `AgentDrawer` UI:** Gated on live Phase 5c results.
- **Google Trends CSVs (`CaseStudyPage`):** Awaiting owner-supplied static CSV exports (no scraping).
- **Manual keyboard & screen-reader pass (`docs/accessibility.md`):** Checklist ready for owner sign-off.
