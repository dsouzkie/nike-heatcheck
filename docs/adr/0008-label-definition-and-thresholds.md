# ADR-0008: Markdown-Onset Label Definition, Eligibility, and Anti-Leakage Peer Rule

Status: Accepted

## Context
The H&M dataset contains anonymized, normalized transaction prices (`price`) with no explicit discount flag or inventory level. Product families (`product_code`) contain multiple colorways/variants (`article_id`) whose sales mix shifts over time. Computing a naive family mean price would conflate colorway-mix shifts with true markdowns, and single-week price dips can reflect promo noise rather than sustained clearance.

Additionally, the label's 2-week persistence rule peeks one week ahead (`w+1`). Using that same definition inside the `peer_markdown_rate` feature at week `t` would introduce temporal leakage from week `t+1`.

## Decision
1. **Weekly ISO grain:** Aggregate transactions by `(article_id, week_start)` where `week_start = date_trunc('week', t_dat)` (ISO Monday).
2. **Like-for-like Price Index:**
   - For each `(article_id, week_start)`, compute `weekly_median_price(a, w)` and `ref_price(a, w)` = median of `weekly_median_price` over the strictly preceding 8 calendar weeks `[w - 8 weeks, w - 1 week]` (excluding week `w`).
   - Article price index `pi(a, w) = weekly_median_price(a, w) / ref_price(a, w)`.
   - Family price index `PI(f, w)` = sales-weighted mean of `pi(a, w)` over the family's articles with a valid `ref_price` sold in week `w`.
3. **Markdown week (target definition):** `PI(f, w) <= 0.85` (15%+ below trailing reference) **and** `PI(f, w + 7 days) <= 0.90` (2-week persistence).
4. **Onset week:** First markdown week not preceded by a markdown week in the previous 4 weeks `[w - 4 weeks, w - 1 week]`.
5. **Forward target `y_Nw(f, t)`:** Equals `1` if an onset occurs in `(t, t + N weeks]` for $N \in \{2, 4, 6\}$ (primary $N = 4$), else `0`.
6. **Eligibility & right-censoring:**
   - Include `(f, t)` only when `weeks_since_first_sale >= 8`, weekly units `units_w >= 5` (configurable `min_weekly_units`), `PI(f, t)` is defined, and the family is **not** already in markdown at week `t` (neither `is_markdown_week(f, t)` nor `is_markdown_confirmed_as_of(f, t)`).
   - For each horizon $N$, rows with `t > max_week - N weeks` have `y_Nw = NULL` (right-censored) and are excluded from training/evaluation for that horizon.
7. **Anti-leakage `peer_markdown_rate(t)` feature:**
   - Defined strictly point-in-time as of the end of week `t`: a peer family in the same `product_type_name` (excluding family `f` itself) is counted as in markdown at week `t` if `PI(peer, t - 7 days) <= 0.85 AND PI(peer, t) <= 0.90` (confirmed by week `t`, zero lookahead to `t+1`).

## Alternatives Considered
- **Family-level median price without like-for-like normalization:** Simpler, but triggers false markdowns when cheaper colorways gain share.
- **Single-week threshold (`PI <= 0.85` without persistence):** Sensitive to brief flash sales and low-volume price noise.
- **Using label's `is_markdown_week` for `peer_markdown_rate`:** Rejected because it leaks week `t+1` prices into week `t` features and would fail automated truncation leakage tests.

## Consequences
- **Positive:** Clean, interpretable like-for-like markdown signal; strictly point-in-time features guaranteed by automated truncation tests; sensitivity to `(0.85, 0.90)` thresholds is measured and published in `docs/label-validation.md`.
- **Negative:** Families with fewer than 8 weeks of history or sparse sales (<5 units/week) are excluded from scoring, which we state transparently in `docs/model-card.md`.
- **Follow-ups:** Validate threshold sensitivity across `(0.80/0.85)`, `(0.85/0.90)`, and `(0.90/0.95)` on the full H&M dataset in Phase 1.
