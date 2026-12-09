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

    if len(unique_weeks) >= 2 and n_bootstrap > 0:
        for _ in range(n_bootstrap):
            sampled = rng.integers(0, len(unique_weeks), size=len(unique_weeks))
            idx = np.concatenate([week_indices[i] for i in sampled])
            bt = yt[idx]
            bs = ys[idx]
            bw = np.concatenate(
                [np.full(len(week_indices[i]), pos) for pos, i in enumerate(sampled)]
            )
            if np.sum(bt) > 0:
                boot_pr.append(float(average_precision_score(bt, bs)))
            boot_brier.append(float(brier_score_loss(bt, np.clip(bs, 0.0, 1.0))))
            pk_b, _ = _weekly_precision_recall_at_k(bt, bs, bw, (primary_k,))
            boot_pk.append(pk_b[primary_k])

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
        med_lt = float(np.median(lead_times))
        q25, q75 = np.percentile(lead_times, [25, 75])
        iqr_lt = (float(q25), float(q75))
    else:
        med_lt = 0.0
        iqr_lt = (0.0, 0.0)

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
