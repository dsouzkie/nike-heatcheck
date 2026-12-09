from __future__ import annotations

from datetime import date, timedelta

import pytest

from heatcheck_ml.splits import (
    SplitConfig,
    assert_no_label_window_straddle,
    build_rolling_origin_splits,
)


def test_rolling_origin_splits_enforce_gap_n_plus_1_and_calibration_slice() -> None:
    start = date(2018, 11, 12)
    weeks = [start + timedelta(weeks=i) for i in range(93)]
    cfg = SplitConfig(
        horizon_weeks=4,
        n_val_folds=4,
        val_weeks=8,
        cal_weeks=4,
        holdout_weeks=12,
    )

    folds, holdout = build_rolling_origin_splits(weeks, cfg)
    assert len(folds) == 4
    assert len(holdout.eval_weeks) == 12
    assert cfg.gap_weeks == 5  # N + 1

    for fold in folds:
        assert len(fold.eval_weeks) == 8
        assert len(fold.cal_weeks) == 4
        assert len(fold.core_train_weeks) >= 12
        # Gap between core_train end and cal start >= N + 1 weeks
        assert (fold.cal_weeks[0] - fold.core_train_weeks[-1]).days >= 5 * 7
        # Gap between cal end and eval start >= N + 1 weeks
        assert (fold.eval_weeks[0] - fold.cal_weeks[-1]).days >= 5 * 7
        # No overlap with holdout
        assert fold.eval_weeks[-1] < holdout.eval_weeks[0]

    # Holdout also respects gap >= N + 1 from its calibration slice
    assert (holdout.eval_weeks[0] - holdout.cal_weeks[-1]).days >= 5 * 7
    assert (holdout.cal_weeks[0] - holdout.core_train_weeks[-1]).days >= 5 * 7


def test_straddle_validator_catches_family_label_window_overlap() -> None:
    start = date(2020, 1, 6)
    w = lambda idx: start + timedelta(weeks=idx)  # noqa: E731

    # Valid: family f1 at w(0) has label window through w(5); eval starts at w(5) -> gap == 5 OK
    valid_train = [("f1", w(0)), ("f2", w(0))]
    valid_eval = [("f1", w(5)), ("f2", w(6))]
    assert_no_label_window_straddle(valid_train, valid_eval, horizon_weeks=4)

    # Invalid: family f1 at w(1) has persistence check at w(6), overlapping eval at w(5) -> FAILS!
    straddling_train = [("f1", w(1)), ("f2", w(0))]
    straddling_eval = [("f1", w(5)), ("f2", w(6))]
    with pytest.raises(ValueError, match="straddles"):
        assert_no_label_window_straddle(straddling_train, straddling_eval, horizon_weeks=4)
