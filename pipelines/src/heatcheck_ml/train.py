"""LightGBM training, dedicated out-of-sample calibration, and bounded Optuna tuning."""

from __future__ import annotations

from datetime import date
from typing import Any

import lightgbm as lgb
import numpy as np
import optuna
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss

from heatcheck_ml.baselines import CalendarAgeBaseline
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.splits import FoldSpec

DEFAULT_LGBM_PARAMS: dict[str, Any] = {
    "objective": "binary",
    "metric": "average_precision",
    "n_estimators": 300,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 50,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "reg_alpha": 0.1,
    "reg_lambda": 1.0,
    "random_state": 42,
    "n_jobs": -1,
    "verbose": -1,
}


class CalibratedLgbmModel:
    """LightGBM binary classifier with probability calibration fitted on a separate slice."""

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        merged = dict(DEFAULT_LGBM_PARAMS)
        if params:
            merged.update(params)
        self.params = merged
        self.classifier = lgb.LGBMClassifier(**merged)
        self._calibrator_kind: str = "none"
        self._iso: IsotonicRegression | None = None
        self._platt: LogisticRegression | None = None

    def fit(
        self,
        train_df: pd.DataFrame,
        y_train: np.ndarray,
        cal_df: pd.DataFrame,
        y_cal: np.ndarray,
        sample_weight: np.ndarray | None = None,
    ) -> CalibratedLgbmModel:
        x_tr = train_df[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
        self.classifier.fit(x_tr, y_train, sample_weight=sample_weight)

        # Fit calibration strictly on the dedicated out-of-sample calibration slice
        if len(cal_df) >= 20 and len(np.unique(y_cal)) == 2:
            raw_cal = self.predict_raw_proba(cal_df)
            eps = 1e-6
            logits_cal = np.log(
                np.clip(raw_cal, eps, 1.0 - eps) / (1.0 - np.clip(raw_cal, eps, 1.0 - eps))
            )

            platt = LogisticRegression(C=1.0, max_iter=500)
            platt.fit(logits_cal.reshape(-1, 1), y_cal)
            platt_p = platt.predict_proba(logits_cal.reshape(-1, 1))[:, 1]
            platt_brier = float(brier_score_loss(y_cal, platt_p))

            iso = IsotonicRegression(out_of_bounds="clip")
            iso.fit(raw_cal, y_cal)
            iso_p = np.asarray(iso.predict(raw_cal), dtype=float)
            iso_brier = float(brier_score_loss(y_cal, iso_p))

            raw_brier = float(brier_score_loss(y_cal, raw_cal))
            # Pick Platt if it improves over raw and beats isotonic; otherwise isotonic if better
            if platt_brier <= iso_brier and platt_brier <= raw_brier:
                self._calibrator_kind = "platt"
                self._platt = platt
            elif iso_brier < raw_brier:
                self._calibrator_kind = "isotonic"
                self._iso = iso
            else:
                self._calibrator_kind = "none"
        return self

    def predict_raw_proba(self, df: pd.DataFrame) -> np.ndarray:
        x = df[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
        proba = np.asarray(self.classifier.predict_proba(x), dtype=float)
        return np.asarray(proba[:, 1], dtype=float)

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        raw = self.predict_raw_proba(df)
        if self._calibrator_kind == "platt" and self._platt is not None:
            eps = 1e-6
            clipped = np.clip(raw, eps, 1.0 - eps)
            logits = np.log(clipped / (1.0 - clipped))
            proba = np.asarray(self._platt.predict_proba(logits.reshape(-1, 1)), dtype=float)
            return np.asarray(proba[:, 1], dtype=float)
        if self._calibrator_kind == "isotonic" and self._iso is not None:
            return np.asarray(np.clip(self._iso.predict(raw), 0.0, 1.0), dtype=float)
        return np.asarray(np.clip(raw, 0.0, 1.0), dtype=float)


def tune_lgbm_hyperparams(
    df: pd.DataFrame,
    val_folds: list[FoldSpec],
    target_col: str = "y_4w",
    n_trials: int = 10,
    seed: int = 42,
) -> dict[str, Any]:
    """Bounded Optuna hyperparameter search strictly on rolling validation folds."""
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    def objective(trial: optuna.Trial) -> float:
        params: dict[str, Any] = {
            "n_estimators": trial.suggest_int("n_estimators", 150, 450, step=50),
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.1, log=True),
            "num_leaves": trial.suggest_int("num_leaves", 15, 63),
            "min_child_samples": trial.suggest_int("min_child_samples", 30, 150),
            "subsample": trial.suggest_float("subsample", 0.7, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            "reg_alpha": trial.suggest_float("reg_alpha", 1e-3, 5.0, log=True),
            "reg_lambda": trial.suggest_float("reg_lambda", 1e-3, 10.0, log=True),
            "random_state": seed,
        }
        fold_scores: list[float] = []
        for fold in val_folds:
            tr = df[df["week_start"].isin(fold.core_train_weeks)]
            ev = df[df["week_start"].isin(fold.eval_weeks)]
            if len(tr) == 0 or len(ev) == 0:
                continue
            y_tr = tr[target_col].to_numpy(dtype=int)
            y_ev = ev[target_col].to_numpy(dtype=int)
            if np.sum(y_ev) == 0:
                continue
            clf = lgb.LGBMClassifier(**{**DEFAULT_LGBM_PARAMS, **params})
            clf.fit(tr[list(FEATURE_COLUMNS)].to_numpy(dtype=float), y_tr)
            proba = np.asarray(
                clf.predict_proba(ev[list(FEATURE_COLUMNS)].to_numpy(dtype=float)),
                dtype=float,
            )
            preds = np.asarray(proba[:, 1], dtype=float)
            fold_scores.append(float(average_precision_score(y_ev, preds)))
        return float(np.mean(fold_scores)) if fold_scores else 0.0

    sampler = optuna.samplers.TPESampler(seed=seed)
    study = optuna.create_study(direction="maximize", sampler=sampler)
    study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
    return {**DEFAULT_LGBM_PARAMS, **study.best_params, "random_state": seed}


def compute_shock_sample_weights(
    week_series: pd.Series,
    shock_start: date = date(2020, 3, 2),
    shock_end: date = date(2020, 4, 27),
    shock_weight: float = 0.25,
) -> np.ndarray:
    """Assign ``shock_weight`` to rows inside [shock_start, shock_end] and 1.0 elsewhere."""
    in_shock = (week_series >= shock_start) & (week_series <= shock_end)
    return np.asarray(np.where(in_shock.to_numpy(), shock_weight, 1.0), dtype=float)


def _logit(p: np.ndarray) -> np.ndarray:
    clipped = np.clip(np.asarray(p, dtype=float), 1e-5, 1.0 - 1e-5)
    return np.asarray(np.log(clipped / (1.0 - clipped)), dtype=float)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return np.asarray(1.0 / (1.0 + np.exp(-np.clip(x, -30.0, 30.0))), dtype=float)


class PooledOofCalibratedLgbm:
    """LightGBM calibrated via pooled internal temporal OOF predictions across many weeks."""

    def __init__(
        self,
        params: dict[str, Any] | None = None,
        method: str = "sigmoid",
        n_oof_folds: int = 4,
        gap_weeks: int = 5,
    ) -> None:
        if method not in ("sigmoid", "isotonic_smoothed"):
            raise ValueError(f"Unsupported calibration method: {method}")
        merged = dict(DEFAULT_LGBM_PARAMS)
        if params:
            merged.update(params)
        self.params = merged
        self.method = method
        self.n_oof_folds = n_oof_folds
        self.gap_weeks = gap_weeks
        self.classifier = lgb.LGBMClassifier(**merged)
        self._platt: LogisticRegression | None = None
        self._iso: IsotonicRegression | None = None

    def fit(
        self,
        train_df: pd.DataFrame,
        y_train: np.ndarray,
        sample_weight: np.ndarray | None = None,
    ) -> PooledOofCalibratedLgbm:
        wks = sorted(train_df["week_start"].unique())
        oof_raw: list[np.ndarray] = []
        oof_y: list[np.ndarray] = []

        # Build chronological internal OOF blocks across the training window
        if len(wks) >= self.n_oof_folds * 3 + self.gap_weeks + 2:
            block_size = max(2, (len(wks) - self.gap_weeks - 4) // (self.n_oof_folds + 1))
            for k in range(self.n_oof_folds):
                val_end = len(wks) - k * block_size
                val_start = max(self.gap_weeks + 2, val_end - block_size)
                tr_end = val_start - self.gap_weeks
                if tr_end <= 1:
                    continue
                tr_mask = train_df["week_start"].isin(wks[:tr_end]).to_numpy()
                va_mask = train_df["week_start"].isin(wks[val_start:val_end]).to_numpy()
                if int(np.sum(tr_mask)) < 20 or int(np.sum(va_mask)) < 10:
                    continue
                if len(np.unique(y_train[tr_mask])) < 2:
                    continue
                x_sub = train_df.iloc[tr_mask][list(FEATURE_COLUMNS)].to_numpy(dtype=float)
                w_sub = sample_weight[tr_mask] if sample_weight is not None else None
                clf_sub = lgb.LGBMClassifier(**self.params)
                clf_sub.fit(x_sub, y_train[tr_mask], sample_weight=w_sub)
                x_va = train_df.iloc[va_mask][list(FEATURE_COLUMNS)].to_numpy(dtype=float)
                p_va = np.asarray(clf_sub.predict_proba(x_va), dtype=float)[:, 1]
                oof_raw.append(p_va)
                oof_y.append(y_train[va_mask])

        # Fit final classifier on all training rows
        x_full = train_df[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
        self.classifier.fit(x_full, y_train, sample_weight=sample_weight)

        # Fit calibrator on pooled OOF predictions
        if oof_raw:
            pooled_p = np.concatenate(oof_raw)
            pooled_y = np.concatenate(oof_y)
            if len(np.unique(pooled_y)) == 2:
                logits = _logit(pooled_p).reshape(-1, 1)
                platt = LogisticRegression(max_iter=500)
                platt.fit(logits, pooled_y)
                self._platt = platt
                if self.method == "isotonic_smoothed":
                    iso = IsotonicRegression(out_of_bounds="clip")
                    iso.fit(pooled_p, pooled_y)
                    self._iso = iso
        return self

    def predict_raw_proba(self, df: pd.DataFrame) -> np.ndarray:
        x = df[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
        proba = np.asarray(self.classifier.predict_proba(x), dtype=float)
        return np.asarray(proba[:, 1], dtype=float)

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        raw = self.predict_raw_proba(df)
        if self._platt is None:
            return np.asarray(np.clip(raw, 0.0, 1.0), dtype=float)
        platt_p = np.asarray(self._platt.predict_proba(_logit(raw).reshape(-1, 1)), dtype=float)[
            :, 1
        ]
        if self.method == "isotonic_smoothed" and self._iso is not None:
            iso_p = np.asarray(self._iso.predict(raw), dtype=float)
            # Blend 90% isotonic + 10% sigmoid to smooth step edges while preserving calibration
            return np.asarray(np.clip(0.90 * iso_p + 0.10 * platt_p, 0.0, 1.0), dtype=float)
        return np.asarray(np.clip(platt_p, 0.0, 1.0), dtype=float)


class CalendarOffsetLgbmModel:
    """LightGBM initialized with calendar_age log-odds so trees learn residual saturation lift."""

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        merged = dict(DEFAULT_LGBM_PARAMS)
        if params:
            merged.update(params)
        self.params = merged
        self.calendar = CalendarAgeBaseline(prior_strength=20.0)
        self.classifier = lgb.LGBMClassifier(**merged)

    def fit(self, train_df: pd.DataFrame, y_train: np.ndarray) -> CalendarOffsetLgbmModel:
        self.calendar.fit(train_df, y_train)
        init_scores = _logit(self.calendar.predict_proba(train_df))
        x = train_df[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
        self.classifier.fit(x, y_train, init_score=init_scores)
        return self

    def predict_raw_proba(self, df: pd.DataFrame) -> np.ndarray:
        offset = _logit(self.calendar.predict_proba(df))
        x = df[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
        margin = np.asarray(self.classifier.predict(x, raw_score=True), dtype=float)
        return _sigmoid(offset + margin)

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        return self.predict_raw_proba(df)
