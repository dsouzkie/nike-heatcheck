# HeatCheck — Frozen Label Specification (v1.0)

Status: **Frozen (End of Phase 1)**  
Implementation: `pipelines/src/heatcheck_ml/labels.py`  
Decisions: [ADR-0008](adr/0008-label-definition-and-thresholds.md), [ADR-0009](adr/0009-covid-shock-handling.md)

This specification freezes the exact target definition used for Phase 2 modeling, backtesting, and online serving. Any change after Phase 1 requires a new ADR and a full re-run of `validate_labels` and `evaluation-report.md`.

---

## 1. Time Grain & Entity Keys

- **Family:** `family_id = articles.product_code` (zero-padded `VARCHAR`).
- **Variant:** `article_id` (zero-padded `VARCHAR`).
- **Channel:** `sales_channel_id` (`1` = store, `2` = online).
- **Week:** `week_start = CAST(date_trunc('week', t_dat) AS DATE)` (ISO Monday). Week end is `week_end = week_start + 6 days`.

---

## 2. Channel-Controlled, Market-Adjusted Price Index

1. **Cell weekly median price:** For each `(family_id, article_id, sales_channel_id, week_start)`, compute `cell_units = COUNT(*)` and `weekly_median_price = MEDIAN(price)`.
2. **Trailing 8-week reference price (strictly past):**
   $$\text{ref\_price}(a, c, w) = \text{MEDIAN}\big(\text{weekly\_median\_price}(a, c, w')\big) \quad \text{for } w' \in [w - 56\text{d},\, w - 7\text{d}]$$
3. **Family raw price index (`raw_price_index`):** Sales-weighted mean of $\text{weekly\_median\_price}(a, c, w) / \text{ref\_price}(a, c, w)$ across all `(article_id, sales_channel_id)` cells of family $f$ with `ref_price > 0` in week $w$, defined **only when `units_w >= 5`** (`NULL` otherwise).
4. **Global weekly market price index (`market_price_index`):** Sales-weighted mean of `raw_price_index(f, w)` across all families with non-null `raw_price_index` in week $w$.
   - **Point-in-time guarantee:** Depends strictly on transactions with `t_dat <= week_end(w)`. Verified by `test_market_price_index_has_zero_future_leakage` in `pipelines/tests/test_leakage.py`.
5. **Market-adjusted family price index (`price_index`):**
   $$\text{PI}(f, w) = \frac{\text{raw\_price\_index}(f, w)}{\text{market\_price\_index}(w)}$$

---

## 3. Market-Adjusted Markdown & Onset Definitions

- **Minimum history rule (enforced on labels AND eligibility):**
  $$\text{weeks\_since\_first\_sale}(f, w) = \frac{w - \min_u(u \text{ where } f \text{ sold})}{7} \ge 8$$
  Families with `< 8` weeks of history can **never** be labeled as `is_markdown_week` or `is_onset_week`. Verified by `test_labels_enforce_8_week_minimum_history_for_onsets` in `pipelines/tests/test_labels.py`.
- **Markdown week (`is_markdown_week`):**
  $$\text{weeks\_since\_first\_sale}(f, w) \ge 8 \;\land\; \text{PI}(f, w) \le 0.85 \;\land\; \text{PI}(f, w + 7\text{d}) \le 0.90$$
- **Point-in-time confirmed markdown (`is_markdown_confirmed_as_of_t`, used for eligibility & peer feature):**
  $$\text{weeks\_since\_first\_sale}(f, t) \ge 8 \;\land\; \text{PI}(f, t - 7\text{d}) \le 0.85 \;\land\; \text{PI}(f, t) \le 0.90$$
- **Market-adjusted onset week (`is_onset_week`):**
  `is_markdown_week(f, w) == TRUE` AND no `is_markdown_week(f, w') == TRUE` for $w' \in [w - 28\text{d},\, w - 7\text{d}]$ (4-week cooldown).

---

## 4. Forward Targets, Eligibility & Right-Censoring

- **Forward target `y_Nw(f, t)`** for $N \in \{2, 4, 6\}$ (primary $N = 4$):
  - `NULL` (right-censored) if $t > \text{max\_week} - 7(N + 1)\text{ days}$ (final $N + 1$ weeks dropped because an onset at $t + N$ requires the persistence check at $t + N + 1$).
  - `1` if $\exists\, w \in [t + 7\text{d},\, t + 7N\text{d}]$ with `is_onset_week(f, w) == TRUE`.
  - `0` otherwise.
- **Eligibility (`is_eligible`):**
  - `weeks_since_first_sale >= 8`
  - `units_w >= 5`
  - `price_index IS NOT NULL`
  - `NOT is_markdown_week` AND `NOT is_markdown_confirmed_as_of_t` (not already in markdown at week $t$).

---

## 5. Output Schema (`data/features/family_week_labels.parquet`)

`family_id` (`VARCHAR`), `week_start` (`DATE`), `units_w` (`BIGINT`), `raw_price_index` (`DOUBLE`), `market_price_index` (`DOUBLE`), `price_index` (`DOUBLE`), `weeks_since_first_sale` (`INTEGER`), `is_markdown_week` (`BOOLEAN`), `is_markdown_confirmed_as_of_t` (`BOOLEAN`), `is_onset_week` (`BOOLEAN`), `is_eligible` (`BOOLEAN`), `y_2w` (`INTEGER`), `y_4w` (`INTEGER`), `y_6w` (`INTEGER`).
