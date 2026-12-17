# ADR-0011: Dual-Score Contract (`raw_score` + `calibrated_prob`), Top-K Flagging, and Pooled OOF Calibration

Status: Accepted (Post-hoc, holdout previously consumed)

## Context
Phase 2.5 tie diagnostics (`data/features/phase25_diagnostics.json`) uncovered why v1 LightGBM's holdout `Precision@50` collapsed to `0.0933` and its fixed probability threshold emitted `0` flags:
1. **Isotonic tie blocks:** On the v1 holdout (`45,742` rows), raw LightGBM produced `45,742` distinct scores (`tied_at_max = 1`), whereas v1 isotonic calibration fitted on a single 4-week COVID-trough slice collapsed predictions into `150` distinct values with **`29,004` rows (63.4% of the holdout) tied at the maximum `0.1778`**. Ranking on calibrated isotonic output made `Precision@50` and `PR-AUC` arbitrary across a 29k-row tie block.
2. **Static probability cutoff fragility:** Under regime shift (April 2020 lockdown), a static probability threshold tuned on prior folds can emit either `0` flags (LightGBM v1) or `284` false alarms/week (`calendar_age`). Planners operate with a fixed weekly triage budget (`K = 50`).
3. **Single-slice calibration fragility:** Replacing the dedicated 4-week calibration slice with **pooled internal temporal out-of-fold (OOF) calibration** across the full purged training window improved validation Brier (`0.0833` → `0.0817`) and ECE (`0.0236` → `0.0174` for OOF sigmoid; `0.0180` for smoothed OOF isotonic), while eliminating tie blocks (`30,970 / 30,970` distinct scores on `fold_1`).

## Decision (Contract for Phases 3 & 4 — Do Not Implement Until Phase 3/4)
1. **Separate ranking from probability calibration:**
   - Use **`raw_score`** (pre-calibration LightGBM probability/margin) strictly for ranking (`PR-AUC`, `Precision@K`, weekly rank).
   - Use **`calibrated_prob`** (fitted via **pooled internal temporal OOF sigmoid / Platt scaling**) strictly for probability display, Brier score, ECE, and reliability monitoring.
2. **`ml-service` `/score` response contract (Phase 3):**
   - Return `raw_score` (`float`), `calibrated_prob` (`float`), weekly `rank` (`int`, 1-indexed within the scoring week ordered by `raw_score` descending), and `model_version` (`str`).
3. **Production flagging rule (Phases 3 & 4):**
   - A family is flagged (`FlagRaised`) if and only if **`rank <= K`** for the week, where `K` is configurable (default **`K = 50`**, matching weekly planner triage capacity).
4. **PostgreSQL `weekly_scores` schema contract (Phase 4):**
   - Include columns: `raw_score DOUBLE PRECISION NOT NULL`, `calibrated_prob DOUBLE PRECISION NOT NULL`, `rank INTEGER NOT NULL`, and `model_version VARCHAR(64) NOT NULL` (alongside `family_id`, `week_start`, and `is_flagged`).

## Alternatives Considered
- **Ranking on isotonic-calibrated probabilities:** Rejected due to proven 29,004-row tie block on v1 holdout and `PR-AUC` loss on validation (`0.2540` vs. `0.2759` raw).
- **Smoothed OOF isotonic vs. OOF sigmoid:** Both achieved identical validation `P@50` (`0.2881`) and nearly identical Brier (`0.0818` vs `0.0817`), while OOF sigmoid had slightly better validation `ECE` (`0.0174` vs `0.0180`) and is strictly monotonic with zero step artifacts.
- **Static probability threshold for flagging:** Kept as a secondary diagnostic only; rejected as the primary production rule because calibration shifts under macro shocks cause wild flag-volume swings.

## Consequences
- **Positive:** Eliminates tie-induced ranking collapse; guarantees predictable weekly triage volume (`K = 50`); cleanly separates ranking quality from probability calibration in both API contracts and database schema.
- **Negative:** Requires storing and exposing both `raw_score` and `calibrated_prob` across `ml-service`, Kafka `FlagRaised` events, `core-api`, and UI tooltips.
- **Follow-ups:** Implement this exact contract in Phase 3 (`ml-service` OpenAPI schema + scoring job) and Phase 4 (Flyway migration for `weekly_scores`).
