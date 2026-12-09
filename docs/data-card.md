# HeatCheck — Data Card

## Dataset Overview

- **Name:** H&M Personalized Fashion Recommendations
- **Source:** Kaggle Competition (`h-and-m-personalized-fashion-recommendations`)
- **License & Permitted Use:** Non-commercial, academic/research use only per Kaggle competition rules. Raw data is **never** committed to this repository; it is downloaded via `make data` (or `./scripts/task.ps1 data`) using user-supplied Kaggle credentials and tracked locally via DVC (`pipelines/dvc.yaml`).
- **Privacy / PII:** `customer_id` values are pre-hashed strings provided by H&M. HeatCheck never exposes `customer_id` via any API or UI; customer records are only aggregated into family-week metrics (e.g., `new_buyer_ratio`, `avg_customer_age`).

---

## Entity Mapping (Nike Analogy)

| H&M Field | HeatCheck Domain Concept | Rationale |
|---|---|---|
| `product_code` | **Product Family** (e.g., franchise) | Groups all colorways/variants of a single product design. |
| `article_id` | **Variant** (e.g., colorway) | Preserved as zero-padded `VARCHAR`. Tracking active variants per family mirrors colorway saturation. |
| `product_type_name` | **Peer Rollup Category** | Used for `peer_markdown_rate` and larger-sample category context. |
| `sales_channel_id` | **Channel** (`1` = store, `2` = online) | Tracks channel mix shifts (`online_share`). |

---

## Curated Parquet Schema

Produced by `heatcheck_ml.ingest` via DuckDB:

1. `data/curated/transactions/` (Parquet partitioned by `year_month`):
   - `t_dat` (`DATE`)
   - `customer_id` (`VARCHAR`)
   - `article_id` (`VARCHAR`, zero-padded)
   - `price` (`DOUBLE`, anonymized normalized price)
   - `sales_channel_id` (`INTEGER`)
2. `data/curated/articles.parquet`:
   - `article_id` (`VARCHAR`), `product_code` (`VARCHAR`), `prod_name`, `product_type_name`, `product_group_name`, `colour_group_name`, `department_name`, `index_name`, `section_name`, `garment_group_name`, plus metadata columns.
3. `data/curated/customers.parquet`:
   - `customer_id` (`VARCHAR`), `FN`, `Active`, `club_member_status`, `fashion_news_frequency`, `age`, `postal_code` (`VARCHAR`).

---

## Profiling Summary (Real H&M Dataset)

> Numbers below will be populated strictly from `data/curated/profile.json` after running `make data` with Kaggle credentials (per Operating Contract Rule 3: never fabricate results).

| Metric | Value |
|---|---|
| `transactions` row count | `TBD (run make data with Kaggle credentials)` |
| `transactions` date range (`t_dat`) | `TBD (run make data with Kaggle credentials)` |
| `articles` row count (distinct variants) | `TBD (run make data with Kaggle credentials)` |
| Distinct product families (`product_code`) | `TBD (run make data with Kaggle credentials)` |
| `customers` row count | `TBD (run make data with Kaggle credentials)` |
| Notable null rates (`customers.age`, `FN`, `Active`) | `TBD (run make data with Kaggle credentials)` |

---

## Known Data Limitations

- **No stock-on-hand / inventory levels:** Oversupply must be inferred from price erosion and sales velocity decay.
- **Anonymized normalized prices:** Prices are scaled; markdown onset must be inferred from like-for-like relative drops against each article's trailing median price (Phase 1).
- **Short horizon (~2 years):** Roughly one seasonal repeat, so seasonality baselines are critical.
- **Purchases only:** No clicks, impressions, or add-to-cart signals.
