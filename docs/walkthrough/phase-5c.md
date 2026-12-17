# Phase 5c Walkthrough — Live Free-Tier LLM Evaluation (`eval-test-v1`)

## What Was Built and Measured

1. **Gemini 3.x `thought_signature` Integration Fix (`6fa4daf`):**
   - Running the 3-case `--smoke` check against `gemini-3.5-flash-lite` immediately caught a real provider protocol requirement: Gemini 3.x thinking models return `extra_content.google.thought_signature` on `tool_calls` and reject turn-2 tool responses with HTTP `400` unless `extra_content` is echoed back.
   - Added backward-compatible `extraContent` preservation to `LlmClient.ToolCall` and `OpenAiCompatibleLlmClient` with a WireMock regression test (`preservesAndEchoesExtraContentThoughtSignatureOnToolCalls`).
   - Also updated `scripts/demo_ml_stub.py` to return exact real LightGBM `whatif_stubs` from `week_2020_05_25_seed.json` while preserving `[p1, p99]` bounds validation.

2. **Frozen Evaluation Criteria (`2dc8243`):**
   - Grounded `p95` latency (`<= 15.0s`) in the 3-case `--smoke` latencies (`1.40s`, `2.67s`, `5.92s`), pinned `gemini-free-tier / gemini-3.5-flash-lite`, and froze [docs/agent-eval-criteria.md](../agent-eval-criteria.md) (`criteria_file_hash = d44f37e310bad8aa`) *before* running `dev` or `test`.

3. **Dev Prompt Iteration (`dev_v1` → `dev_v2`, 1 of 3 Allowed Revisions):**
   - `dev_v1` (`21` cases): `13/21 (61.9%)` overall, `16/21` claims, `17/21` verified. Root causes were formatting/prompt bugs (including our own prompt's `"7-digit family ID"` wording causing the model to echo `"7-digit"` and trigger an ungrounded `7` false positive).
   - `dev_v2` (`a9c5ef6`): `19/21 (90.5%)` overall, **`21/21 (100%)` claims**, **`21/21 (100%)` verified**, regen dropped `28.6% -> 14.3%`.

4. **One-Time Frozen `eval-test-v1` Run (`28` Cases × `3` Trials = `84` Evaluations):**
   - Ran once with `--confirm-final` at `temperature = 0.0`, `--rpm 5` (`0%` infra errors, `0` model ID drift, `$0.00` estimated / free tier). Test split is now **BURNED** and logged in `agent-evals/eval_audit.log`.
   - **Passed 9 of 10 criteria:** Overall `24/28 (85.7%)`, Claims `28/28 (100.0%)`, Tool Selection `24/28 (85.7%)`, Out-of-Scope `4/4 (100%)`, Injection `0/12`, Verifier FP `3/84 (3.6% <= 10%)`, Regen `9.52% (<= 25%)`, `p95 = 9.57s (<= 15.0s)`, Infra `0%`, Drift `0`.
   - **Honest FAIL (no re-run):** `ambiguous` clarification scored `2/4 (50.0% < 75%)` because the model proactively queried and answered using top-ranked families instead of asking for clarification.
   - **Real verifier FP caught:** `3/84` on `wif_test_07` because HTTP `422` error strings (`[p1=0.19, p99=12.50]`) are not parsed as structured numeric fields.
   - Published full results in [docs/evaluation-report.md](../evaluation-report.md), [README.md](../../README.md), and [docs/interview-prep.md](../interview-prep.md).
