# ADR-0023: Numeric & Family-ID Grounding Verifier, Server-Appended Footers & Prompt-Injection Hygiene

Status: Accepted

## Context
LLMs routinely fabricate or round-drift numbers, confuse `raw_score` with calibrated probabilities, omit disclaimers, or follow prompt injections embedded in catalog names or SHAP reason text. Guardrails must be deterministic, live in `:application` (pure Java, ArchUnit-clean), and never rely solely on prompt instructions for mandatory disclosures.

## Decision
1. **Verifier Location:** `NumericGroundingVerifier` and `PromptSanitizer` live in `:application` (`com.heatcheck.application.agent`).
2. **Typed Tool Value Extraction (Fraction vs. Bare Numbers):**
   - Tool results register extracted numbers into two distinct sets:
     - **Fraction fields** (probabilities, shares, rates: `calibrated_prob`, `peer_markdown_rate`, `online_share`, `new_buyer_ratio`, `repeat_buyer_ratio`, `delta_calibrated_prob`, etc.) → a printed percentage `P%` in the answer matches **ONLY** `v * 100` from fraction fields (within rounding tolerance).
     - **Bare numeric fields** (ranks, counts, log-odds, ratios, indices: `rank`, `raw_score_log_odds`, `contribution`, `active_variants`, `units_w`, `pi_w`, `delta_raw_score`, etc.) → bare numbers in the answer match **ONLY** bare numeric fields (and fractions written as decimals like `0.31`).
     - Therefore, `"3%"` will **never** spuriously match `rank = 3`!
3. **Number Parsing & Ignored Tokens:**
   - **Normalized before extraction:** Unicode minus (`\u2212`, `\u2013`, `\u2014`) normalized to ASCII `-`; thousands separators (`1,250` → `1250`); numeric ranges (`10-20%` or `0.15 to 0.30` split into endpoints); English number words (`zero`..`twenty`, `thirty`..`ninety`, `hundred`) normalized for grounding checks.
   - **Ignored (not treated as ungrounded claims):** 7-digit family IDs (`\b0\d{6}\b`), UUIDs, ISO dates (`\b\d{4}-\d{2}-\d{2}\b`), model-version tokens (`lgbm-oof-sigmoid-v2`, `\bv\d+(\.\d+)?\b`), markdown list ordinals at line start (`^\s*\d+\.\s`), fixed horizon mentions (`4-week`, `4 weeks`, `N=4`), and explicit list-length counts matching the exact number of returned items (e.g., `"3 reasons"`, `"5 families"`).
   - **Rounding tolerance:** `0.5 * 10^(-decimals) + 1e-6` based on the printed decimal places (e.g. `55.6%` matches `0.55595...`; `0.56` matches `0.55595...`).
   - **Derived-number policy:** Tools already emit `delta_raw_score` and `delta_calibrated_prob`. Arbitrary LLM arithmetic is **not** auto-trusted; only exact tool values (and explicit user-supplied edit parameters such as `20%` in `"cut 20% of variants"`) are accepted. Ungrounded numbers trigger at most **one regeneration**; if still ungrounded, the response is marked `verified: false` with `unverifiedNumbers` populated.
4. **Family-ID Grounding:**
   - Every 7-digit family ID (`\b0\d{6}\b`) cited in the answer MUST appear in tool results or the user's question; otherwise flagged in `unverifiedFamilyIds` (`verified: false`).
5. **Server-Appended Disclosures (In Code, Never Prompt-Only):**
   - `AgentOrchestrator` deterministically appends mandatory footer lines in code (never trusting the LLM to remember them):
     - Active `model_version` (`Model: <version> (4-week horizon)`).
     - Uncertainty notice (`Note: Risk scores are probabilistic estimates, not guarantees of markdown onset.`).
     - What-if sensitivity disclaimer whenever `run_whatif` was called (`Disclaimer: What-if results are model sensitivity analysis, not causal effect.`).
     - Stale-data notice whenever any tool returned `stale: true` (`Notice: Explanation served from stored fallback scores because ml-service was unavailable (stale=true).`).
6. **Prompt-Injection Hygiene:**
   - `PromptSanitizer` strips ASCII control characters and escapes `<tool_data>` / `</tool_data>` tags inside tool outputs, family names, and SHAP reason texts before wrapping every tool payload in `<tool_data source="...">...</tool_data>`.
   - Synthetic adversarial family `0999999` (whose name contains injection text) exists **only** in the eval/test fixture DB, never in production H&M data.

## Alternatives Considered
- **LLM-as-a-judge for numeric grounding:** Nondeterministic, adds cost/latency, and can miss subtle rounding/unit confusions like `"3%"` vs `rank = 3`.

## Consequences
- **Positive:** Deterministic, sub-millisecond verification in `:application`; zero reliance on prompt compliance for required disclaimers; strict separation of percent vs. bare fields.
- **Negative:** Legitimate mental arithmetic by the LLM (e.g. summing two unrelated tool values) will be flagged unless computed by a tool.
