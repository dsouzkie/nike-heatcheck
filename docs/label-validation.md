# Phase 1 — Label Validation Report (Market-Adjusted Onsets)

Generated directly from `data/curated/` via `heatcheck_ml.validate_labels` (see [label-spec.md](label-spec.md) and ADR-0008; primary thresholds `0.85 / 0.90`, minimum history `>= 8` weeks).

## 1. Threshold Sensitivity (0.80 / 0.85 / 0.90)

| Thresholds (`PI_w / PI_{w+1}`) | Total Family-Weeks | Market-Adjusted Onsets | Eligible Rows (`N=4`) | Pos Rate `N=2` | Pos Rate `N=4` | Pos Rate `N=6` |
|---|---:|---:|---:|---:|---:|---:|
| `0.80 / 0.85` | 1,210,518 | 14,834 | 379,763 | 4.84% | 9.48% | 13.55% |
| `0.85 / 0.90` | 1,210,518 | 16,936 | 367,910 | 5.68% | 11.14% | 15.87% |
| `0.90 / 0.95` | 1,210,518 | 19,488 | 353,400 | 6.81% | 13.30% | 18.81% |

### Top-5 Peak Weeks by Threshold

- **`0.80 / 0.85`:** `2020-06-15` (1,069), `2019-06-17` (916), `2018-12-17` (915), `2019-12-16` (855), `2020-03-02` (556)
- **`0.85 / 0.90`:** `2020-06-15` (1,220), `2018-12-17` (1,069), `2019-06-17` (1,067), `2019-12-16` (986), `2020-03-02` (610)
- **`0.90 / 0.95`:** `2020-06-15` (1,353), `2019-06-17` (1,189), `2018-12-17` (1,174), `2019-12-16` (1,078), `2020-05-18` (615)

## 2. Market-Adjusted Onsets by Calendar Week

![Market-adjusted onsets](figures/phase-1/onset_seasonality.png)

## 3. Sampled Families (20 Families: Market-Adjusted `PI(f, w)`)

![Sampled families](figures/phase-1/sample_20_families.png)

Sampled `product_code` families: `0316441`, `0301656`, `0373506`, `0559616`, `0614854`, `0618800`, `0664647`, `0507909`, `0337991`, `0573716`, `0652356`, `0608776`, `0399087`, `0399201`, `0570004`, `0519583`, `0456163`, `0534164`, `0584631`, `0600886`.
