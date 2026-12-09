# Phase 1 — Label Validation Report

Generated directly from `data/curated/` via `heatcheck_ml.validate_labels` (ADR-0008 thresholds: primary `0.85 / 0.90`).

## 1. Threshold Sensitivity (Eligible Family-Weeks)

| Thresholds (`PI_w / PI_{w+1}`) | Total Family-Weeks | Detected Onsets | Eligible Rows (`N=4`) | Pos Rate `N=2` | Pos Rate `N=4` | Pos Rate `N=6` |
|---|---:|---:|---:|---:|---:|---:|
| `0.80 / 0.85` | 1,210,518 | 35,121 | 348,912 | 7.61% | 15.24% | 22.04% |
| `0.85 / 0.90` | 1,210,518 | 40,551 | 334,258 | 8.92% | 17.81% | 25.66% |
| `0.90 / 0.95` | 1,210,518 | 48,894 | 314,899 | 10.95% | 21.81% | 31.21% |

## 2. Onset Distribution by Calendar Week (Seasonality)

![Onset seasonality](figures/phase-1/onset_seasonality.png)

**Top 5 peak onset weeks:**

- `2020-06-15`: 2,658 family markdown onsets
- `2019-06-17`: 2,130 family markdown onsets
- `2018-12-17`: 2,086 family markdown onsets
- `2019-12-16`: 1,905 family markdown onsets
- `2019-11-25`: 1,113 family markdown onsets

## 3. Sampled Families (20 Families: `PI(f, w)` & Detected Onsets)

![Sampled families](figures/phase-1/sample_20_families.png)

Sampled `product_code` families: `0653706`, `0572127`, `0599718`, `0316441`, `0300024`, `0417951`, `0301656`, `0664133`, `0373506`, `0559616`, `0614854`, `0573937`, `0618800`, `0536139`, `0664319`, `0560221`, `0399223`, `0664405`, `0664647`, `0507909`.
