"""Unit tests for the ensemble math in flask_app.app.ensemble.

Uses synthetic (datetime, instrument)-indexed series — no Qlib provider needed.
"""

import numpy as np
import pandas as pd
import pytest

from flask_app.app.ensemble import (
    combine_predictions,
    daily_ic,
    evaluate_predictions,
    ic_weights,
    zscore_by_day,
)


def _series(values, days=("2026-01-02", "2026-01-05"), instruments=("AAPL", "MSFT", "GOOGL")):
    index = pd.MultiIndex.from_product(
        [pd.to_datetime(days), list(instruments)], names=["datetime", "instrument"]
    )
    return pd.Series(values, index=index, dtype=float)


class TestZscoreByDay:
    def test_each_day_normalized_independently(self):
        pred = _series([1.0, 2.0, 3.0, 10.0, 20.0, 30.0])
        z = zscore_by_day(pred)
        for _, day in z.groupby(level=0):
            assert day.mean() == pytest.approx(0.0)
            assert day.std() == pytest.approx(1.0)
        # Both days have identical relative ordering, so identical z-scores
        first, second = z.iloc[:3].to_numpy(), z.iloc[3:].to_numpy()
        np.testing.assert_allclose(first, second)

    def test_zero_variance_day_maps_to_zero(self):
        pred = _series([5.0, 5.0, 5.0, 1.0, 2.0, 3.0])
        z = zscore_by_day(pred)
        assert (z.iloc[:3] == 0.0).all()
        assert z.iloc[3:].std() == pytest.approx(1.0)


class TestIcWeights:
    def test_proportional_to_positive_ics(self):
        weights = ic_weights({"lgb": 0.06, "xgboost": 0.03, "linear": 0.01})
        assert weights["lgb"] == pytest.approx(0.6)
        assert weights["xgboost"] == pytest.approx(0.3)
        assert weights["linear"] == pytest.approx(0.1)
        assert sum(weights.values()) == pytest.approx(1.0)

    def test_negative_ic_gets_zero_weight(self):
        weights = ic_weights({"good": 0.05, "bad": -0.10})
        assert weights["good"] == pytest.approx(1.0)
        assert weights["bad"] == 0.0

    def test_all_nonpositive_falls_back_to_equal(self):
        weights = ic_weights({"a": -0.02, "b": float("nan")})
        assert weights == {"a": 0.5, "b": 0.5}


class TestCombinePredictions:
    def test_equal_weight_of_identical_rankings_preserves_order(self):
        a = _series([1.0, 2.0, 3.0, 1.0, 2.0, 3.0])
        b = _series([10.0, 20.0, 30.0, 10.0, 20.0, 30.0])
        combined = combine_predictions({"a": a, "b": b})
        # Same cross-sectional ordering in both models -> identical z-scores
        np.testing.assert_allclose(combined.to_numpy(), zscore_by_day(a).to_numpy())

    def test_full_weight_on_one_model_reproduces_it(self):
        a = _series([1.0, 2.0, 3.0, 3.0, 2.0, 1.0])
        b = _series([3.0, 2.0, 1.0, 1.0, 2.0, 3.0])
        combined = combine_predictions({"a": a, "b": b}, weights={"a": 1.0, "b": 0.0})
        np.testing.assert_allclose(combined.to_numpy(), zscore_by_day(a).to_numpy())

    def test_weighted_mean_of_zscores(self):
        a = _series([1.0, 2.0, 3.0, 1.0, 2.0, 3.0])
        b = _series([3.0, 2.0, 1.0, 3.0, 2.0, 1.0])  # opposite ranking
        combined = combine_predictions({"a": a, "b": b}, weights={"a": 0.75, "b": 0.25})
        expected = 0.75 * zscore_by_day(a) + 0.25 * zscore_by_day(b)
        np.testing.assert_allclose(combined.to_numpy(), expected.to_numpy())

    def test_partial_coverage_renormalizes_weights(self):
        a = _series([1.0, 2.0, 3.0, 1.0, 2.0, 3.0])
        b = a.iloc[:3]  # model b only covers the first day
        combined = combine_predictions({"a": a, "b": b}, weights={"a": 0.5, "b": 0.5})
        # Second day only has model a; its z-scores should pass through unscaled
        expected = zscore_by_day(a).iloc[3:]
        pd.testing.assert_series_equal(
            combined.loc[expected.index], expected, check_names=False
        )

    def test_empty_input_raises(self):
        with pytest.raises(ValueError):
            combine_predictions({})


class TestEvaluation:
    def test_perfect_predictions_have_ic_one(self):
        labels = _series([0.01, 0.02, 0.03, -0.01, 0.00, 0.01])
        metrics = evaluate_predictions(labels.copy(), labels)
        assert metrics["ic"] == pytest.approx(1.0)
        assert metrics["rank_ic"] == pytest.approx(1.0)
        assert metrics["days"] == 2

    def test_inverted_predictions_have_ic_minus_one(self):
        labels = _series([0.01, 0.02, 0.03, -0.01, 0.00, 0.01])
        metrics = evaluate_predictions(-labels, labels)
        assert metrics["ic"] == pytest.approx(-1.0)
        assert metrics["rank_ic"] == pytest.approx(-1.0)

    def test_daily_ic_drops_single_instrument_days(self):
        index = pd.MultiIndex.from_tuples(
            [
                (pd.Timestamp("2026-01-02"), "AAPL"),
                (pd.Timestamp("2026-01-02"), "MSFT"),
                (pd.Timestamp("2026-01-05"), "AAPL"),  # lone instrument
            ],
            names=["datetime", "instrument"],
        )
        pred = pd.Series([1.0, 2.0, 3.0], index=index)
        label = pd.Series([0.01, 0.02, 0.03], index=index)
        ics = daily_ic(pred, label)
        assert len(ics) == 1

    def test_nan_labels_are_ignored(self):
        pred = _series([1.0, 2.0, 3.0, 1.0, 2.0, 3.0])
        labels = _series([0.01, 0.02, 0.03, np.nan, np.nan, np.nan])
        metrics = evaluate_predictions(pred, labels)
        assert metrics["days"] == 1
        assert metrics["ic"] == pytest.approx(1.0)
