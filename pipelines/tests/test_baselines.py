from __future__ import annotations

import numpy as np
import pandas as pd

from heatcheck_ml.baselines import (
    CalendarAgeBaseline,
    LogisticBaseline,
    SaleWeekCalendarBaseline,
    VelocityDropBaseline,
)


def _synthetic_frame(n: int = 200) -> tuple[pd.DataFrame, np.ndarray]:
    rng = np.random.default_rng(42)
    week_num = rng.integers(1, 53, size=n)
    age = rng.integers(8, 60, size=n)
    vel = rng.uniform(0.3, 1.5, size=n)
    is_sale_week = ((week_num >= 24) & (week_num <= 26)) | (week_num >= 50)
    prob = np.clip(0.05 + 0.35 * is_sale_week + 0.2 * (vel < 0.7), 0.01, 0.95)
    y = (rng.uniform(size=n) < prob).astype(int)

    df = pd.DataFrame(
        {
            "family_id": [f"fam_{i % 20}" for i in range(n)],
            "week_start": pd.date_range("2019-01-07", periods=n, freq="D"),
            "week_of_year": week_num,
            "weeks_since_first_sale": age,
            "velocity_ratio": vel,
            "active_variants": rng.integers(1, 10, size=n).astype(float),
            "pi_w": rng.uniform(0.86, 1.05, size=n),
            "peer_markdown_rate": rng.uniform(0.0, 0.3, size=n),
            "online_share": rng.uniform(0.2, 0.9, size=n),
            "week_of_year_sin": np.sin(2 * np.pi * week_num / 52.0),
            "week_of_year_cos": np.cos(2 * np.pi * week_num / 52.0),
            "weeks_to_season_end": np.where(week_num <= 26, 26 - week_num, 52 - week_num),
            "prior_year_onset": rng.integers(0, 2, size=n).astype(float),
        }
    )
    # Inject a few NaNs to verify graceful imputation
    df.loc[0, "velocity_ratio"] = np.nan
    df.loc[1, "pi_w"] = np.nan
    return df, y


def test_all_four_baselines_fit_and_predict_valid_probabilities() -> None:
    df, y = _synthetic_frame(200)
    train_df, test_df = df.iloc[:150], df.iloc[150:]
    y_train = y[:150]

    models = [
        VelocityDropBaseline(),
        CalendarAgeBaseline(),
        SaleWeekCalendarBaseline(),
        LogisticBaseline(),
    ]
    for model in models:
        model.fit(train_df, y_train)
        preds = model.predict_proba(test_df)
        assert preds.shape == (len(test_df),)
        assert np.all(np.isfinite(preds))
        assert np.all((preds >= 0.0) & (preds <= 1.0))
