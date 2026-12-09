# ADR-0008: Market-Adjusted, Channel-Controlled Markdown-Onset Label & Anti-Leakage Peer Rule

Status: Accepted (Amended in Phase 1 review)

## Context
The H&M dataset contains anonymized, normalized transaction prices (`price`) with no explicit discount flag or inventory level. Three confounding effects distort naive markdown labels:
1. **Colorway & channel mix shifts:** Product families (`product_code`) span multiple colorways (`article_id`) and two channels (`sales_channel_id`: `1` = store, `2` = online) whose baseline prices differ. Aggregating across variants or channels can manufacture fake price drops or spikes (>1.2x) when mix shifts.
2. **Low-volume noise:** Family-weeks with 1–4 transactions exhibit noisy median prices.
3. **Market-wide seasonal promotions:** In raw H&M data, onsets spike sharply in mid-June (summer sale), mid-December (winter sale), and Black Friday. If the target label is dominated by scheduled market-wide promos, a model can score well by memorizing `week_of_year` rather than learning franchise saturation / unplanned clearance.

Additionally, the label's 2-week persistence rule peeks one week ahead (`w+1`). Using that same definition inside the `peer_markdown_rate` feature at week `t` would introduce temporal leakage from week `t+1`.

## Decision
1. **Weekly ISO grain:** Aggregate transactions by `(article_id, sales_channel_id, week_start)` where `week_start = date_trunc('week', t_dat)` (ISO Monday).
2. **Channel- and variant-controlled Price Index (`raw_pi`):**
   - For each `(article_id, sales_channel_id, week_start)`, compute `weekly_median_price(a, c, w)` and `ref_price(a, c, w)` = median of `weekly_median_price` over the strictly preceding 8 calendar weeks `[w - 8 weeks, w - 1 week]` (excluding week `w`).
   - Cell price index `pi(a, c, w) = weekly_median_price(a, c, w) / ref_price(a, c, w)`.
   - Family raw price index `raw_pi(f, w)` = sales-weighted mean of `pi(a, c, w)` over all `(article_id, sales_channel_id)` cells of family `f` with a valid `ref_price` in week `w`, gated on `units_w >= min_weekly_units` (default `5`) to filter low-volume price noise.
3. **Market-adjusted Price Index (`price_index` / `rel_pi`):**
   - Compute the global weekly market price index `market_pi(w)` = sales-weighted mean of `raw_pi(f, w)` across all families with valid `raw_pi` in week `w` (strictly point-in-time: uses only week `w` and trailing 8 weeks `< w`).
   - Define `price_index(f, w) = raw_pi(f, w) / market_pi(w)`.
   - Market-wide seasonal sales where every product drops together keep `price_index ~ 1.0`. Families that go on markdown **earlier** or **deeper** than the market drop below `0.85` ("market-adjusted onsets").
4. **Markdown week (target definition):** `weeks_since_first_sale >= 8` **and** `price_index(f, w) <= 0.85` **and** `price_index(f, w + 7 days) <= 0.90` (8-week minimum history + 2-week persistence).
5. **Onset week:** First markdown week not preceded by a markdown week in the previous 4 weeks `[w - 4 weeks, w - 1 week]`.
6. **Forward target `y_Nw(f, t)`:** Equals `1` if a market-adjusted onset occurs in `(t, t + N weeks]` for $N \in \{2, 4, 6\}$ (primary $N = 4$), else `0`.
7. **Eligibility & right-censoring:**
   - Include `(f, t)` only when `weeks_since_first_sale >= 8`, `units_w >= 5`, `price_index(f, t)` is defined, and the family is **not** already in markdown at week `t`.
   - Exclude right-censored final $N$ weeks (`y_Nw = NULL`).
8. **Anti-leakage `peer_markdown_rate(t)` feature:**
   - Defined strictly point-in-time as of `week_end(t)`: a peer family in the same `product_type_name` (excluding `f`) is counted as in markdown at week `t` if `price_index(peer, t - 7 days) <= 0.85 AND price_index(peer, t) <= 0.90` (zero lookahead to `t+1`).

## Alternatives Considered
- **Unadjusted `raw_pi` as target:** Rejected after Phase 1 validation revealed top onset weeks were mid-June/mid-December/Black Friday market-wide sales.
- **Combining online & store channels before computing `ref_price`:** Rejected because channel-mix shifts between store and online create spurious price drops and spikes.

## Consequences
- **Positive:** Target directly measures off-cycle or deeper-than-market markdowns (closer to unplanned franchise clearance); channel-mix artifacts and low-volume spikes are removed; `market_pi(t)` remains strictly point-in-time (zero temporal leakage).
- **Negative:** Slightly lower onset count than raw seasonal sales, making the prediction task harder and more honest — which is why Phase 2 benchmarks against a calendar-only baseline (`week_of_year` + prior-year onset) using PR-AUC, precision@K, and lead time.
