"""Baseline models for honest comparison against LightGBM (Section 5.6)."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

LOGISTIC_FEATURES: tuple[str, ...] = (
    "velocity_ratio",
    "active_variants",
    "pi_w",
    "peer_markdown_rate",
    "online_share",
    "weeks_since_first_sale",
    "week_of_year_sin",
    "week_of_year_cos",
)


def _age_bucket(age: pd.Series) -> pd.Series:
    return pd.cut(
        age.fillna(8),
        bins=[-1, 13, 25, 51, 10000],
        labels=["8_13w", "14_25w", "26_51w", "52w_plus"],
    ).astype(str)


class VelocityDropBaseline:
    """Baseline 1: flags families whose 4w velocity dropped relative to prior 4w."""

    def __init__(self) -> None:
        self._model = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                ("clf", LogisticRegression(C=1.0, max_iter=500)),
            ]
        )

    def fit(self, df: pd.DataFrame, y: np.ndarray) -> VelocityDropBaseline:
        x = df[["velocity_ratio"]].to_numpy(dtype=float)
        self._model.fit(x, y)
        return self

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        x = df[["velocity_ratio"]].to_numpy(dtype=float)
        return np.asarray(self._model.predict_proba(x)[:, 1], dtype=float)


class CalendarAgeBaseline:
    """Baseline 2: empirical-Bayes smoothed onset rate by (week_of_year, age_bucket)."""

    def __init__(self, prior_strength: float = 20.0) -> None:
        self.prior_strength = prior_strength
        self._global_rate: float = 0.1
        self._week_rates: dict[int, float] = {}
        self._cell_rates: dict[tuple[int, str], float] = {}

    def fit(self, df: pd.DataFrame, y: np.ndarray) -> CalendarAgeBaseline:
        work = pd.DataFrame(
            {
                "woy": df["week_of_year"].astype(int).to_numpy(),
                "age_b": _age_bucket(df["weeks_since_first_sale"]).to_numpy(),
                "y": np.asarray(y, dtype=float),
            }
        )
        self._global_rate = float(work["y"].mean()) if len(work) > 0 else 0.1

        wk_grp = work.groupby("woy")["y"].agg(["sum", "count"])
        self._week_rates = {
            int(k): float(
                (row["sum"] + self.prior_strength * self._global_rate)
                / (row["count"] + self.prior_strength)
            )
            for k, row in wk_grp.iterrows()
        }

        cell_grp = work.groupby(["woy", "age_b"])["y"].agg(["sum", "count"])
        self._cell_rates = {}
        for (woy, age_b), row in cell_grp.iterrows():
            wk_prior = self._week_rates.get(int(woy), self._global_rate)
            rate = (row["sum"] + self.prior_strength * wk_prior) / (
                row["count"] + self.prior_strength
            )
            self._cell_rates[(int(woy), str(age_b))] = float(rate)
        return self

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        woys = df["week_of_year"].astype(int).to_numpy()
        age_bs = _age_bucket(df["weeks_since_first_sale"]).to_numpy()
        preds = np.empty(len(df), dtype=float)
        for i, (woy, age_b) in enumerate(zip(woys, age_bs, strict=True)):
            val = self._cell_rates.get(
                (int(woy), str(age_b)),
                self._week_rates.get(int(woy), self._global_rate),
            )
            preds[i] = val
        return np.clip(preds, 0.0, 1.0)


class SaleWeekCalendarBaseline:
    """Baseline 3: strong calendar baseline with sale-week proximity + prior-year onset."""

    def __init__(self) -> None:
        self._cal_age = CalendarAgeBaseline(prior_strength=20.0)
        self._meta = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                ("clf", LogisticRegression(C=0.5, max_iter=500)),
            ]
        )

    def _design(self, df: pd.DataFrame) -> np.ndarray:
        cal_rate = self._cal_age.predict_proba(df)
        woy = df["week_of_year"].astype(float).to_numpy()
        # Proximity to major June (w24-26) and December (w50-52) sale lead-in windows
        in_june_lead = ((woy >= 20) & (woy <= 26)).astype(float)
        in_dec_lead = ((woy >= 46) & (woy <= 52)).astype(float)
        prior_yr = (
            df["prior_year_onset"].fillna(0.0).to_numpy(dtype=float)
            if "prior_year_onset" in df.columns
            else np.zeros(len(df), dtype=float)
        )
        return np.column_stack(
            [
                cal_rate,
                in_june_lead,
                in_dec_lead,
                df["weeks_to_season_end"].to_numpy(dtype=float),
                df["week_of_year_sin"].to_numpy(dtype=float),
                df["week_of_year_cos"].to_numpy(dtype=float),
                df["weeks_since_first_sale"].to_numpy(dtype=float),
                prior_yr,
            ]
        )

    def fit(self, df: pd.DataFrame, y: np.ndarray) -> SaleWeekCalendarBaseline:
        self._cal_age.fit(df, y)
        self._meta.fit(self._design(df), y)
        return self

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        return np.asarray(self._meta.predict_proba(self._design(df))[:, 1], dtype=float)


class LogisticBaseline:
    """Baseline 4: regularized logistic regression on a compact feature subset."""

    def __init__(self) -> None:
        self._model = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                ("clf", LogisticRegression(C=0.5, max_iter=500)),
            ]
        )

    def fit(self, df: pd.DataFrame, y: np.ndarray) -> LogisticBaseline:
        x = df[list(LOGISTIC_FEATURES)].to_numpy(dtype=float)
        self._model.fit(x, y)
        return self

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        x = df[list(LOGISTIC_FEATURES)].to_numpy(dtype=float)
        return np.asarray(self._model.predict_proba(x)[:, 1], dtype=float)
