"""Rare-event classification metrics, multi-K precision/recall, bootstrap CIs, and lead time."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss


def _weekly_precision_recall_at_k(
    y_true: np.ndarray,
    y_score: np.ndarray,
    weeks: np.ndarray,
    capacities: Sequence[int],
) -> tuple[dict[int, float], dict[int, float]]:
    by_week: dict[object, list[int]] = defaultdict(list)
    for idx, wk in enumerate(weeks):
        by_week[wk].append(idx)

    prec_lists: dict[int, list[float]] = {k: [] for k in capacities}
    rec_lists: dict[int, list[float]] = {k: [] for k in capacities}

    for idxs in by_week.values():
        idx_arr = np.asarray(idxs, dtype=int)
        wt = y_true[idx_arr]
        ws = y_score[idx_arr]
        order = np.argsort(-ws, kind="mergesort")
        wt_sorted = wt[order]
        total_pos = int(np.sum(wt_sorted))

        for k in capacities:
            k_eff = min(k, len(wt_sorted))
            hits = int(np.sum(wt_sorted[:k_eff]))
            prec_lists[k].append(hits / float(k_eff) if k_eff > 0 else 0.0)
            if total_pos > 0:
                rec_lists[k].append(hits / float(total_pos))

    precision_at_k = {k: float(np.mean(vals)) if vals else 0.0 for k, vals in prec_lists.items()}
    recall_at_k = {k: float(np.mean(vals)) if vals else 0.0 for k, vals in rec_lists.items()}
    return precision_at_k, recall_at_k


def compute_classification_metrics(
    y_true: np.ndarray,
    y_score: np.ndarray,
    weeks: np.ndarray,
    capacities: Sequence[int] = (20, 50, 100, 200),
    primary_k: int = 50,
    n_bootstrap: int = 300,
    seed: int = 42,
) -> dict[str, Any]:
    """Compute rare-event metrics, base-rate references, and week-block 95% bootstrap CIs."""
    yt = np.asarray(y_true, dtype=int)
    ys = np.asarray(y_score, dtype=float)
    wk_arr = np.asarray(weeks)

    base_rate = float(np.mean(yt)) if len(yt) > 0 else 0.0
    base_rate_brier = base_rate * (1.0 - base_rate)
    pr_auc = float(average_precision_score(yt, ys)) if np.sum(yt) > 0 else 0.0
    brier = float(brier_score_loss(yt, np.clip(ys, 0.0, 1.0))) if len(yt) > 0 else 0.0

    prec_k, rec_k = _weekly_precision_recall_at_k(yt, ys, wk_arr, capacities)

    # Week-block bootstrap 95% CIs
    unique_weeks = np.unique(wk_arr)
    week_indices = [np.where(wk_arr == w)[0] for w in unique_weeks]
    rng = np.random.default_rng(seed)

    boot_pr: list[float] = []
    boot_brier: list[float] = []
    boot_pk: list[float] = []

    # Precompute per-week P@K once (exact equivalence, avoids O(N) Python loop per bootstrap)
    week_pk_arr = np.empty(len(unique_weeks), dtype=float)
    for wi, idx_arr in enumerate(week_indices):
        wt_w = yt[idx_arr]
        ws_w = ys[idx_arr]
        order_w = np.argsort(-ws_w, kind="mergesort")
        k_eff = min(primary_k, len(idx_arr))
        week_pk_arr[wi] = float(np.sum(wt_w[order_w[:k_eff]])) / float(k_eff) if k_eff > 0 else 0.0

    if len(unique_weeks) >= 2 and n_bootstrap > 0:
        for _ in range(n_bootstrap):
            sampled = rng.integers(0, len(unique_weeks), size=len(unique_weeks))
            idx = np.concatenate([week_indices[i] for i in sampled])
            bt = yt[idx]
            bs = ys[idx]
            if np.sum(bt) > 0:
                boot_pr.append(float(average_precision_score(bt, bs)))
            boot_brier.append(float(brier_score_loss(bt, np.clip(bs, 0.0, 1.0))))
            boot_pk.append(float(np.mean(week_pk_arr[sampled])))

    def _ci(vals: list[float], fallback: float) -> tuple[float, float]:
        if not vals:
            return (fallback, fallback)
        lo, hi = np.percentile(vals, [2.5, 97.5])
        return (float(lo), float(hi))

    return {
        "n_rows": int(len(yt)),
        "n_positives": int(np.sum(yt)),
        "base_rate": base_rate,
        "base_rate_brier": base_rate_brier,
        "pr_auc": pr_auc,
        "pr_auc_ci95": _ci(boot_pr, pr_auc),
        "brier_score": brier,
        "brier_ci95": _ci(boot_brier, brier),
        "primary_k": primary_k,
        "precision_at_k": prec_k,
        "recall_at_k": rec_k,
        "primary_precision_ci95": _ci(boot_pk, prec_k.get(primary_k, 0.0)),
    }


def choose_threshold_for_capacity(
    y_score: np.ndarray,
    weeks: np.ndarray,
    target_k: int = 50,
) -> float:
    """Choose a global score threshold on validation folds matching ~target_k flags/week."""
    scores = np.asarray(y_score, dtype=float)
    n_weeks = len(np.unique(weeks))
    if n_weeks == 0 or len(scores) == 0:
        return 0.5
    total_budget = min(len(scores), target_k * n_weeks)
    sorted_scores = np.sort(scores)[::-1]
    return float(sorted_scores[total_budget - 1])


def compute_lead_time_metrics(
    family_ids: np.ndarray,
    weeks: np.ndarray,
    y_score: np.ndarray,
    y_true: np.ndarray,
    true_onsets: Sequence[tuple[str, date]],
    threshold: float,
    horizon_weeks: int = 4,
) -> dict[str, Any]:
    """Compute first-flag lead time (strictly t < w_onset) and weekly false-alarm rate."""
    flagged_weeks_by_family: dict[str, list[date]] = defaultdict(list)
    for fam, wk, sc in zip(family_ids, weeks, y_score, strict=True):
        if float(sc) >= threshold:
            flagged_weeks_by_family[str(fam)].append(wk)

    for fam in flagged_weeks_by_family:
        flagged_weeks_by_family[fam].sort()

    lead_times: list[int] = []
    for fam, onset_wk in true_onsets:
        window_start = onset_wk - timedelta(weeks=horizon_weeks)
        window_end = onset_wk - timedelta(weeks=1)
        prior_flags = [
            wk
            for wk in flagged_weeks_by_family.get(str(fam), [])
            if window_start <= wk <= window_end
        ]
        if prior_flags:
            first_flag = prior_flags[0]
            lead_w = (onset_wk - first_flag).days // 7
            lead_times.append(int(lead_w))

    n_weeks = max(len(np.unique(weeks)), 1)
    flagged_mask = np.asarray(y_score, dtype=float) >= threshold
    total_flagged = int(np.sum(flagged_mask))
    false_alarms = int(np.sum(flagged_mask & (np.asarray(y_true, dtype=int) == 0)))

    total_onsets = len(true_onsets)
    caught = len(lead_times)
    ge_2w = sum(1 for lt in lead_times if lt >= 2)

    if lead_times:
        med_lt: float | None = float(np.median(lead_times))
        q25, q75 = np.percentile(lead_times, [25, 75])
        iqr_lt: tuple[float, float] | None = (float(q25), float(q75))
    else:
        med_lt = None
        iqr_lt = None

    return {
        "threshold": float(threshold),
        "total_onsets": total_onsets,
        "caught_onsets": caught,
        "onset_catch_rate": caught / float(total_onsets) if total_onsets > 0 else 0.0,
        "median_lead_time_weeks": med_lt,
        "iqr_lead_time_weeks": iqr_lt,
        "pct_flagged_ge_2w": ge_2w / float(total_onsets) if total_onsets > 0 else 0.0,
        "flagged_per_week": total_flagged / float(n_weeks),
        "false_alarms_per_week": false_alarms / float(n_weeks),
        "false_alarm_share": false_alarms / float(total_flagged) if total_flagged > 0 else 0.0,
        "lead_times": lead_times,
    }


def compute_tie_stats(scores: np.ndarray) -> dict[str, Any]:
    """Count distinct score values and rows tied at the maximum score."""
    arr = np.asarray(scores, dtype=float)
    if len(arr) == 0:
        return {"n_rows": 0, "distinct_scores": 0, "max_score": 0.0, "tied_at_max": 0}
    max_val = float(np.max(arr))
    tied_max = int(np.sum(np.isclose(arr, max_val, rtol=0.0, atol=1e-12)))
    return {
        "n_rows": int(len(arr)),
        "distinct_scores": int(len(np.unique(arr))),
        "max_score": max_val,
        "tied_at_max": tied_max,
    }


def compute_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> float:
    """Compute Expected Calibration Error across equal-width bins in [0, 1]."""
    yt = np.asarray(y_true, dtype=float)
    yp = np.clip(np.asarray(y_prob, dtype=float), 0.0, 1.0)
    if len(yt) == 0:
        return 0.0
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for b in range(n_bins):
        lo, hi = edges[b], edges[b + 1]
        mask = (yp >= lo) & (yp <= hi if b == n_bins - 1 else yp < hi)
        cnt = int(np.sum(mask))
        if cnt > 0:
            acc = float(np.mean(yt[mask]))
            conf = float(np.mean(yp[mask]))
            ece += (cnt / float(len(yt))) * abs(acc - conf)
    return float(ece)


def _top_k_flag_mask(y_score: np.ndarray, weeks: np.ndarray, top_k: int) -> np.ndarray:
    scores = np.asarray(y_score, dtype=float)
    mask = np.zeros(len(scores), dtype=bool)
    by_week: dict[object, list[int]] = defaultdict(list)
    for idx, wk in enumerate(weeks):
        by_week[wk].append(idx)
    for idxs in by_week.values():
        idx_arr = np.asarray(idxs, dtype=int)
        order = np.argsort(-scores[idx_arr], kind="mergesort")
        selected = idx_arr[order[: min(top_k, len(idx_arr))]]
        mask[selected] = True
    return mask


def compute_lead_time_top_k(
    family_ids: np.ndarray,
    weeks: np.ndarray,
    y_score: np.ndarray,
    y_true: np.ndarray,
    true_onsets: Sequence[tuple[str, date]],
    top_k: int = 50,
    horizon_weeks: int = 4,
) -> dict[str, Any]:
    """Compute first-flag lead time under top-K-per-week flagging (matched capacity)."""
    flagged_mask = _top_k_flag_mask(y_score, weeks, top_k)
    flagged_weeks_by_family: dict[str, list[date]] = defaultdict(list)
    for fam, wk, is_flagged in zip(family_ids, weeks, flagged_mask, strict=True):
        if is_flagged:
            flagged_weeks_by_family[str(fam)].append(wk)

    for fam in flagged_weeks_by_family:
        flagged_weeks_by_family[fam].sort()

    lead_times: list[int] = []
    for fam, onset_wk in true_onsets:
        window_start = onset_wk - timedelta(weeks=horizon_weeks)
        window_end = onset_wk - timedelta(weeks=1)
        prior_flags = [
            wk
            for wk in flagged_weeks_by_family.get(str(fam), [])
            if window_start <= wk <= window_end
        ]
        if prior_flags:
            lead_w = (onset_wk - prior_flags[0]).days // 7
            lead_times.append(int(lead_w))

    n_weeks = max(len(np.unique(weeks)), 1)
    total_flagged = int(np.sum(flagged_mask))
    false_alarms = int(np.sum(flagged_mask & (np.asarray(y_true, dtype=int) == 0)))
    total_onsets = len(true_onsets)
    caught = len(lead_times)
    ge_2w = sum(1 for lt in lead_times if lt >= 2)

    if lead_times:
        med_lt: float | None = float(np.median(lead_times))
        q25, q75 = np.percentile(lead_times, [25, 75])
        iqr_lt: tuple[float, float] | None = (float(q25), float(q75))
    else:
        med_lt = None
        iqr_lt = None

    return {
        "top_k": int(top_k),
        "total_onsets": total_onsets,
        "caught_onsets": caught,
        "onset_catch_rate": caught / float(total_onsets) if total_onsets > 0 else 0.0,
        "median_lead_time_weeks": med_lt,
        "iqr_lead_time_weeks": iqr_lt,
        "pct_flagged_ge_2w": ge_2w / float(total_onsets) if total_onsets > 0 else 0.0,
        "flagged_per_week": total_flagged / float(n_weeks),
        "false_alarms_per_week": false_alarms / float(n_weeks),
        "false_alarm_share": false_alarms / float(total_flagged) if total_flagged > 0 else 0.0,
        "lead_times": lead_times,
    }


def compute_paired_bootstrap_diff(
    y_true: np.ndarray,
    scores_a: np.ndarray,
    scores_b: np.ndarray,
    weeks: np.ndarray,
    family_ids: np.ndarray,
    true_onsets: Sequence[tuple[str, date]],
    primary_k: int = 50,
    horizon_weeks: int = 4,
    n_bootstrap: int = 300,
    seed: int = 42,
) -> dict[str, Any]:
    """Paired week-block bootstrap 95% CIs for (model A minus model B) metric differences."""
    yt = np.asarray(y_true, dtype=int)
    sa = np.asarray(scores_a, dtype=float)
    sb = np.asarray(scores_b, dtype=float)
    wk_arr = np.asarray(weeks)
    fam_arr = np.asarray(family_ids)

    pr_a = float(average_precision_score(yt, sa)) if np.sum(yt) > 0 else 0.0
    pr_b = float(average_precision_score(yt, sb)) if np.sum(yt) > 0 else 0.0
    pk_a, _ = _weekly_precision_recall_at_k(yt, sa, wk_arr, (primary_k,))
    pk_b, _ = _weekly_precision_recall_at_k(yt, sb, wk_arr, (primary_k,))

    lt_a = compute_lead_time_top_k(fam_arr, wk_arr, sa, yt, true_onsets, primary_k, horizon_weeks)
    lt_b = compute_lead_time_top_k(fam_arr, wk_arr, sb, yt, true_onsets, primary_k, horizon_weeks)

    unique_weeks = np.unique(wk_arr)
    week_indices = [np.where(wk_arr == w)[0] for w in unique_weeks]

    # Map each onset to its nearest preceding eval week index for paired week-block resampling
    mask_a = _top_k_flag_mask(sa, wk_arr, primary_k)
    mask_b = _top_k_flag_mask(sb, wk_arr, primary_k)
    flagged_a: dict[str, list[date]] = defaultdict(list)
    flagged_b: dict[str, list[date]] = defaultdict(list)
    for fam, wk, fa, fb in zip(fam_arr, wk_arr, mask_a, mask_b, strict=True):
        if fa:
            flagged_a[str(fam)].append(wk)
        if fb:
            flagged_b[str(fam)].append(wk)

    # Pre-bucket onsets by onset week so resampling weeks resamples onsets cleanly
    onset_hits_by_week: dict[object, list[tuple[int, int]]] = defaultdict(list)
    for fam, onset_wk in true_onsets:
        lo = onset_wk - timedelta(weeks=horizon_weeks)
        hi = onset_wk - timedelta(weeks=2)
        ha = int(any(lo <= w <= hi for w in flagged_a.get(str(fam), [])))
        hb = int(any(lo <= w <= hi for w in flagged_b.get(str(fam), [])))
        # Anchor onset to week (onset_wk - 2w) if in eval weeks, else nearest eval week
        anchor = onset_wk - timedelta(weeks=2)
        onset_hits_by_week[anchor].append((ha, hb))

    rng = np.random.default_rng(seed)
    boot_pr_diff: list[float] = []
    boot_pk_diff: list[float] = []
    boot_ge2_diff: list[float] = []

    # Precompute per-week P@K for A and B once before bootstrap loop
    week_pka = np.empty(len(unique_weeks), dtype=float)
    week_pkb = np.empty(len(unique_weeks), dtype=float)
    for wi, idx_arr in enumerate(week_indices):
        wt_w = yt[idx_arr]
        k_eff = min(primary_k, len(idx_arr))
        oa = np.argsort(-sa[idx_arr], kind="mergesort")
        ob = np.argsort(-sb[idx_arr], kind="mergesort")
        week_pka[wi] = float(np.sum(wt_w[oa[:k_eff]])) / float(k_eff) if k_eff > 0 else 0.0
        week_pkb[wi] = float(np.sum(wt_w[ob[:k_eff]])) / float(k_eff) if k_eff > 0 else 0.0

    if len(unique_weeks) >= 2 and n_bootstrap > 0:
        for _ in range(n_bootstrap):
            sampled = rng.integers(0, len(unique_weeks), size=len(unique_weeks))
            idx = np.concatenate([week_indices[i] for i in sampled])
            bt = yt[idx]
            bsa = sa[idx]
            bsb = sb[idx]
            if np.sum(bt) > 0:
                boot_pr_diff.append(
                    float(average_precision_score(bt, bsa))
                    - float(average_precision_score(bt, bsb))
                )
            boot_pk_diff.append(float(np.mean(week_pka[sampled] - week_pkb[sampled])))

            sampled_onsets = [
                pair for i in sampled for pair in onset_hits_by_week.get(unique_weeks[i], [])
            ]
            if sampled_onsets:
                n_on = float(len(sampled_onsets))
                ge2_a = sum(p[0] for p in sampled_onsets) / n_on
                ge2_b = sum(p[1] for p in sampled_onsets) / n_on
                boot_ge2_diff.append(ge2_a - ge2_b)

    def _ci(vals: list[float], fallback: float) -> tuple[float, float]:
        if not vals:
            return (fallback, fallback)
        lo_v, hi_v = np.percentile(vals, [2.5, 97.5])
        return (float(lo_v), float(hi_v))

    pr_diff = pr_a - pr_b
    pk_diff = pk_a[primary_k] - pk_b[primary_k]
    ge2_diff = float(lt_a["pct_flagged_ge_2w"]) - float(lt_b["pct_flagged_ge_2w"])

    return {
        "pr_auc_diff": pr_diff,
        "pr_auc_diff_ci95": _ci(boot_pr_diff, pr_diff),
        "p_at_k_diff": pk_diff,
        "p_at_k_diff_ci95": _ci(boot_pk_diff, pk_diff),
        "pct_ge_2w_diff": ge2_diff,
        "pct_ge_2w_diff_ci95": _ci(boot_ge2_diff, ge2_diff),
    }
