# HeatCheck — Session Handoff Checkpoint

**Saved:** 2026-12-10  
**Current Branch:** `feat/phase-2.5-eval-hardening`  
**Do NOT start Phase 3** until Phase 2.5 is completed and reviewed.

---

## Completed Phases

- **Phase 0 (Foundations):** Merged to `main`. Monorepo, ADRs 0001–0007, CI lint/test across Python/Java/Web, DuckDB H&M ingest (`31,788,324` transactions, `105,542` articles, `47,224` families, `1,371,980` customers).
- **Phase 1 (Labels & Features):** On `feat/phase-1-labels-features` (awaiting GitHub remote URL to merge via PR + CI). Frozen label spec in `docs/label-spec.md`, ADR-0008, ADR-0009, 29 point-in-time features, automated leakage tests (including market-index test), and real H&M validation plots.
- **Phase 2 (Modeling & Honest Backtest):** On `feat/phase-2-modeling`. Pre-committed `docs/evaluation-report.md` v0 + ADR-0010, purged `gap = N + 1 = 5` splits + straddle test, 4 baselines, LightGBM + SHAP (`log-odds`) + MLflow, `metrics/baseline.json` v1 CI gate. **Final holdout (`2020-06-01`–`2020-08-17`) is SPENT — do not re-run models on it for tuning/selection.**

---

## Phase 2.5 (Evaluation Hardening) — Current State

### Done & Committed on `feat/phase-2.5-eval-hardening`
- TDD tests (`pipelines/tests/test_phase25_hardening.py`) and implementations in `metrics.py`, `train.py`, and `phase25_hardening.py`:
  - Tie analysis (`compute_tie_stats`), Expected Calibration Error (`compute_ece`), `None` (`N/A`) lead time on 0 catches, top-K-per-week flagging (`compute_lead_time_top_k`), paired week-block bootstrap (`compute_paired_bootstrap_diff`), shock-weight delivery test (`compute_shock_sample_weights`), pooled OOF calibrator (`PooledOofCalibratedLgbm`: `sigmoid` vs `isotonic_smoothed`), and calendar-offset LightGBM (`CalendarOffsetLgbmModel`).
- **All 8 validation-only diagnostics have ALREADY been computed on the real H&M dataset** and saved to `data/features/phase25_diagnostics.json`:
  - **Task 1 (Ties — smoking gun):** On v1 holdout (`45,742` rows), raw LightGBM had `45,742` distinct scores (`tied_at_max = 1`), whereas v1 isotonic calibration collapsed to `150` distinct scores with **`29,004` rows (63.4%) tied at max `0.1778`**.
  - **Task 2 (Raw vs. Calibrated on val):** `lightgbm_raw` `PR-AUC 0.2759`, `P@50 0.2737` vs. `lightgbm_v1_cal` `PR-AUC 0.2540`, `P@50 0.2606`.
  - **Task 3 (Pooled OOF Calibration on val):** `lightgbm_oof_sigmoid` (`PR-AUC 0.2783`, `P@50 0.2881`, `Brier 0.0817`, `ECE 0.0174`) vs. `lightgbm_oof_iso_smooth` (`PR-AUC 0.2772`, `P@50 0.2881`, `Brier 0.0818`, `ECE 0.0180`) vs. v1 4-week slice (`Brier 0.0833`, `ECE 0.0236`).
  - **Task 4 (Shock-weighting audit):** v1 `core_train` ended `2019-12-23` (`0` shock rows across all 4 folds, explaining identical v1 results). Under pooled OOF (`oof_train` ending `2020-03-02`), `4,149` shock rows enter `fold_4` (`0.3081` → `0.3085` PR-AUC).
  - **Task 5 (Paired Bootstrap 95% CIs on val):** `lightgbm_raw - calendar_age`: PR-AUC `+0.0799 [+0.0540, +0.1109]`, P@50 `+0.1344 [+0.0703, +0.1910]`, `>=2w` `+2.29pp [+0.96pp, +3.76pp]`. `lightgbm_raw - sale_week_calendar`: PR-AUC `+0.0851 [+0.0614, +0.1163]`, P@50 `+0.1538 [+0.1015, +0.2091]`, `>=2w` `+2.28pp [+1.17pp, +4.19pp]`.
  - **Task 6 (Top-K=50 flagging on val):** `lightgbm_oof_sigmoid`: `3.0w` med lead, `5.5%` detection rate, `4.0%` flagged `>=2w`, `35.6` FA/wk (vs. `calendar_age` `1.9%` detection, `1.6%` `>=2w`, `43.0` FA/wk). Note plainly that most onsets (~94.5%) are not caught at `K=50` (`322.5` median positives/week).
  - **Task 7 (Calendar-as-offset `init_score` on val):** Beats `calendar_age` (`+0.0569` PR-AUC `[+0.0304, +0.0883]`), trails `lightgbm_raw` (`-0.0230` PR-AUC `[-0.0329, -0.0135]`).
  - **Task 8 (Per-fold & per-slice lift `P@50 / base_rate`):** Folds 1–4: `2.29x`, `5.06x`, `2.90x`, `1.57x` (decay visible in COVID `fold_4`); Slices: `pre_covid` `3.32x`, `covid_regime` `1.68x`, `recent_launch` `1.98x`, `established` `2.57x`.

### Remaining Work to Finish Phase 2.5 Tomorrow
1. Write **ADRs 0011–0013**:
   - `ADR-0011`: `/score` contract (`raw_score`, `calibrated_prob`, weekly `rank`), top-K=50 flagging by `raw_score`, `weekly_scores` schema columns, pooled OOF sigmoid calibration.
   - `ADR-0012`: Bootstrap-CI-derived tolerances for `metrics/baseline.json` v2.
   - `ADR-0013`: Calendar-offset `init_score` post-hoc experiment decision.
2. Update **`docs/evaluation-report.md`** with all Phase 2.5 sections (keep v1 holdout verdict intact, label Phase 2.5 as "post-hoc, holdout previously consumed", replace `0.0w` with `N/A`, add detection rate column, explicit pass/fail criteria table with paired CIs, note most onsets not flagged `>=2w`, note validation excludes summer clearance).
3. Update **`metrics/baseline.json`** to **v2** (bootstrap-derived tolerances) and verify `check_regression.py`.
4. Write **`docs/walkthrough/phase-2.5.md`**, run full `./scripts/task.ps1 lint`, `./scripts/task.ps1 test`, `./scripts/task.ps1 eval`, commit, and **STOP for human review**.

---

## How to Resume Tomorrow

Just say: **"Continue Phase 2.5 from `docs/HANDOFF.md`"** (and optionally share your GitHub repo URL if you want to push branches and open PRs).
