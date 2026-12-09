from __future__ import annotations

import numpy as np
import pandas as pd

from heatcheck_ml.explain import explain_predictions, format_reason_text
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.train import CalibratedLgbmModel


def test_format_reason_text_explicitly_states_log_odds_units() -> None:
    text = format_reason_text("variant_growth_4w", 0.40, 0.312)
    assert "log-odds" in text
    assert "+0.31" in text
    assert "+40%" in text


def test_shap_explainer_returns_deterministic_top_k_reasons() -> None:
    rng = np.random.default_rng(7)
    n = 120
    data = {col: rng.normal(0.0, 1.0, size=n) for col in FEATURE_COLUMNS}
    df = pd.DataFrame(data)
    y = (df["velocity_ratio"] < -0.2).astype(int).to_numpy()

    model = CalibratedLgbmModel(params={"n_estimators": 20, "num_leaves": 7, "random_state": 42})
    model.fit(df.iloc[:80], y[:80], df.iloc[80:100], y[80:100])

    reasons_a = explain_predictions(model, df.iloc[100:103], top_k=3)
    reasons_b = explain_predictions(model, df.iloc[100:103], top_k=3)

    assert len(reasons_a) == 3
    assert reasons_a == reasons_b
    for fam_reasons in reasons_a:
        assert len(fam_reasons) == 3
        for r in fam_reasons:
            assert r.unit == "log-odds"
            assert "log-odds" in r.text
            assert r.direction in ("increases_risk", "decreases_risk")
