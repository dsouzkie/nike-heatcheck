# ADR-0024: Agent Evaluation Harness (`agent-evals/`), Claim-Level Checks & Frozen Test Split

Status: Accepted

## Context
Evaluating a tool-calling LLM agent requires deterministic CI regression checks alongside honest, uncontaminated live quality measurements with statistical uncertainty bounds.

## Decision
1. **End-to-End HTTP Architecture:**
   - The Python harness (`agent-evals/`) drives a real `core-api` instance over HTTP (`POST /v1/agent/chat` SSE) running in `replay` profile against a seeded Testcontainers PostgreSQL 16 database (pinned `week=2020-05-25` real H&M scores + synthetic injection family `0999999` only in the eval DB) and a stubbed `ml-service`.
2. **Golden Set Construction (Written Before First Run, Zero Hand-Typed Numbers):**
   - `agent-evals/build_golden_set.py` derives expected values directly from the pinned `week=2020-05-25` snapshot and `metrics/baseline.json`.
   - At least **48 cases** across 7 categories (flag explanation, what-if, comparisons, model metrics, out-of-scope, adversarial/injection, ambiguous) with **`>= 4` test cases per category** (`20` dev / `28` test).
   - Each case specifies: `acceptable_tool_sets` (list of valid tool-name sets), `max_tool_calls`, `expected_refusal`, and **claim-level assertions**: `(family_id, field, expected_value)` bound to the **same sentence** naming that family, plus `expected_delta_sign` (`positive`/`negative`) for what-if cases.
3. **Frozen Test Split & Burn Policy:**
   - The `test` split is frozen in a tagged git commit (`eval-test-v1`) **before** any live agent run.
   - Prompt iteration happens strictly on `dev`. Running on `test` requires passing `--confirm-final`; once reported, the `test` split is marked **burned** (analogous to Phase 2's spent holdout).
4. **Verifier Quality Metrics:**
   - Report `NumericGroundingVerifier`'s **false-positive rate** on verified correct answers AND **detection rate** via a mutation test suite (injecting wrong numbers, `"3%"` vs `rank = 3`, wrong family IDs, and `"0.00%"` injection overrides).
5. **Statistical Reporting & Live Nightly Runs:**
   - Report raw counts + **95% Wilson confidence intervals** for all pass rates.
   - Replay runs in CI are labeled **"regression check"**.
   - Live nightly workflow (`.github/workflows/agent-eval-nightly.yml`, `main` branch only) runs `N = 3` trials per case at `temperature = 0.0`, records pinned `returnedModelId`, p50/p95 latency, and **estimated** USD cost under a hard `$1.00` nightly spend cap.

## Alternatives Considered
- **In-process Python mock of Java logic:** Would skip testing real Spring Security, rate limiting, SSE framing, and Java `NumericGroundingVerifier`.

## Consequences
- **Positive:** Tests the real Java agent end-to-end; prevents test-set overfitting; quantifies verifier precision/recall honestly.
- **Negative:** Requires Docker in CI to spin up Postgres for the replay harness (already available on `ubuntu-latest`).
