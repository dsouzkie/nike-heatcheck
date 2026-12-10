# Phase 5b Walkthrough — Agent Golden Set, HTTP Eval Harness, Verifier Mutation Suite & CI

## 1. What Was Built

1. **Programmatic 49-Case Golden Set & Frozen Test Tag (`eval-test-v1`):**
   - [agent-evals/build_golden_set.py](file:///c:/Users/chris/Downloads/nike/agent-evals/build_golden_set.py) generated [agent-evals/golden_set.json](file:///c:/Users/chris/Downloads/nike/agent-evals/golden_set.json) (`21` dev + `28` test = **4 test cases per category across all 7 categories**) and [week_2020_05_25_seed.json](file:///c:/Users/chris/Downloads/nike/agent-evals/fixtures/week_2020_05_25_seed.json) directly from pinned `week=2020-05-25` scores and `ml-service` what-if outputs (**zero hand-typed numbers**).
   - Synthetic adversarial family `0999999` is isolated strictly inside the eval DB seed fixture.
   - Committed at `366c559` and tagged **`eval-test-v1`** before any evaluation run.

2. **Verifier Mutation Test Suite (`NumericGroundingVerifierMutationTest`):**
   - Measured **0 / 20 false positives** (`0.0%`, 95% Wilson CI `[0.0000, 0.1611]`) on known-good grounded answers.
   - Measured **29 / 30 mutation detections** (`96.7%`, 95% Wilson CI `[0.8333, 0.9941]`), including 10/10 percent traps (`"3%"` vs `rank = 3`, `"0.00%"`), 5/5 sign flips, and 7/7 ungrounded family IDs.
   - Honestly documented the 1 missed bare-integer collision (`m11`: mutated `rank 2` colliding with `listLengthCounts = 2`) in [docs/evaluation-report.md](file:///c:/Users/chris/Downloads/nike/docs/evaluation-report.md).

3. **HTTP Evaluation Harness (`agent-evals/run_eval.py` + `eval_metrics.py`):**
   - Drives real `core-api` over HTTP SSE (`POST /v1/agent/chat`), enforces `--confirm-final` + audit logging (`eval_audit.log`) for `--split test`, enforces total USD spend caps, computes 95% Wilson CIs, and checks claim-level sentence binding (`(family_id, field, expected_value)` in the same sentence) and what-if delta signs.
   - Unit-tested in [agent-evals/tests/test_eval_harness.py](file:///c:/Users/chris/Downloads/nike/agent-evals/tests/test_eval_harness.py) (wired into `.github/workflows/ci.yml`).

4. **End-to-End HTTP Replay Regression Check & Nightly Live Workflow:**
   - [AgentEvalReplayE2ETest.java](file:///c:/Users/chris/Downloads/nike/core-api/adapters/src/test/java/com/heatcheck/adapters/llm/AgentEvalReplayE2ETest.java) boots `core-api` in `replay` mode against seeded Testcontainers Postgres 16 + WireMock `ml-service` + committed SHA-256 hash-gated fixtures in `agent-evals/fixtures/replay/`. **Note:** these initial replay fixtures are **scripted** (not recorded live model output) until a live `--mode record` run is performed with `LLM_API_KEY`.
   - [.github/workflows/agent-eval-nightly.yml](file:///c:/Users/chris/Downloads/nike/.github/workflows/agent-eval-nightly.yml) schedules `N = 3`, `temperature = 0.0`, `$1.00` cap live dev runs restricted to `main` branch workflows (`LLM_API_KEY` secret never exposed to fork PRs).
