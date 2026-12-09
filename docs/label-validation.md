# Phase 1 — Label Validation Report

Generated directly from `data/curated/` via `heatcheck_ml.validate_labels` (ADR-0008 thresholds: primary `0.85 / 0.90`).

## 1. Threshold Sensitivity (Eligible Family-Weeks)

| Thresholds (`PI_w / PI_{w+1}`) | Total Family-Weeks | Detected Onsets | Eligible Rows (`N=4`) | Pos Rate `N=2` | Pos Rate `N=4` | Pos Rate `N=6` |
|---|---:|---:|---:|---:|---:|---:|
| `0.80 / 0.85` | 1,210,518 | 15,921 | 379,763 | 4.82% | 9.47% | 13.54% |
| `0.85 / 0.90` | 1,210,518 | 18,231 | 367,910 | 5.66% | 11.12% | 15.85% |
| `0.90 / 0.95` | 1,210,518 | 21,096 | 353,400 | 6.78% | 13.27% | 18.78% |

## 2. Onset Distribution by Calendar Week (Seasonality)

![Onset seasonality](figures/phase-1/onset_seasonality.png)

**Top 5 peak onset weeks:**

- `2020-06-15`: 1,264 family markdown onsets
- `2018-12-17`: 1,132 family markdown onsets
- `2019-06-17`: 1,068 family markdown onsets
- `2019-12-16`: 1,039 family markdown onsets
- `2020-03-02`: 638 family markdown onsets

## 3. Sampled Families (20 Families: `PI(f, w)` & Detected Onsets)

![Sampled families](figures/phase-1/sample_20_families.png)

Sampled `product_code` families: `0316441`, `0301656`, `0373506`, `0559616`, `0614854`, `0618800`, `0399223`, `0664647`, `0507909`, `0337991`, `0573716`, `0572998`, `0652356`, `0608776`, `0399087`, `0399201`, `0570004`, `0519583`, `0456163`, `0534164`.
