"""Purged rolling-origin expanding-window splits with dedicated calibration slices (ADR-0010)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class SplitConfig:
    """Configuration for rolling-origin folds and untouched holdout."""

    horizon_weeks: int = 4
    n_val_folds: int = 4
    val_weeks: int = 8
    cal_weeks: int = 4
    holdout_weeks: int = 12

    @property
    def gap_weeks(self) -> int:
        """Purged gap must be >= N + 1 because persistence at w + N + 1 defines y_Nw."""
        return self.horizon_weeks + 1


@dataclass(frozen=True)
class FoldSpec:
    """Chronological week ranges for a single fold (core train -> gap -> cal -> gap -> eval)."""

    name: str
    core_train_weeks: tuple[date, ...]
    cal_weeks: tuple[date, ...]
    eval_weeks: tuple[date, ...]


def build_rolling_origin_splits(
    sorted_weeks: Sequence[date],
    config: SplitConfig | None = None,
) -> tuple[list[FoldSpec], FoldSpec]:
    """Partition sorted unique ISO weeks into expanding validation folds and a final holdout."""
    cfg = config or SplitConfig()
    weeks = tuple(sorted(set(sorted_weeks)))
    gap = cfg.gap_weeks

    holdout_start_idx = len(weeks) - cfg.holdout_weeks
    if holdout_start_idx <= cfg.n_val_folds * cfg.val_weeks + cfg.cal_weeks + 2 * gap:
        raise ValueError(
            f"Not enough weeks ({len(weeks)}) for {cfg.n_val_folds} folds + "
            f"{cfg.holdout_weeks}w holdout with gap={gap} and cal={cfg.cal_weeks}."
        )

    def _make_fold(name: str, eval_start_idx: int, eval_len: int) -> FoldSpec:
        eval_w = weeks[eval_start_idx : eval_start_idx + eval_len]
        cal_end_idx = eval_start_idx - gap  # exclusive
        cal_start_idx = cal_end_idx - cfg.cal_weeks
        core_end_idx = cal_start_idx - gap  # exclusive
        if core_end_idx <= 0:
            raise ValueError(f"Fold {name} has no core training weeks left.")
        return FoldSpec(
            name=name,
            core_train_weeks=weeks[:core_end_idx],
            cal_weeks=weeks[cal_start_idx:cal_end_idx],
            eval_weeks=eval_w,
        )

    val_folds: list[FoldSpec] = []
    first_val_start = holdout_start_idx - cfg.n_val_folds * cfg.val_weeks
    for i in range(cfg.n_val_folds):
        eval_start = first_val_start + i * cfg.val_weeks
        val_folds.append(_make_fold(f"fold_{i + 1}", eval_start, cfg.val_weeks))

    holdout = _make_fold("holdout", holdout_start_idx, cfg.holdout_weeks)
    return val_folds, holdout


def assert_no_label_window_straddle(
    train_pairs: Iterable[tuple[str, date]],
    eval_pairs: Iterable[tuple[str, date]],
    horizon_weeks: int = 4,
) -> None:
    """Fail if any family's (t, t + N + 1] label window in train overlaps eval."""
    max_train_by_family: dict[str, date] = {}
    for fam, wk in train_pairs:
        prev = max_train_by_family.get(fam)
        if prev is None or wk > prev:
            max_train_by_family[fam] = wk

    min_eval_by_family: dict[str, date] = {}
    for fam, wk in eval_pairs:
        prev = min_eval_by_family.get(fam)
        if prev is None or wk < prev:
            min_eval_by_family[fam] = wk

    purge_delta = timedelta(weeks=horizon_weeks + 1)
    for fam, min_eval_wk in min_eval_by_family.items():
        max_tr_wk = max_train_by_family.get(fam)
        if max_tr_wk is not None and max_tr_wk + purge_delta > min_eval_wk:
            raise ValueError(
                f"Family '{fam}' label window straddles train and eval: "
                f"train week {max_tr_wk} needs persistence through "
                f"{max_tr_wk + purge_delta}, overlapping eval week {min_eval_wk}."
            )
