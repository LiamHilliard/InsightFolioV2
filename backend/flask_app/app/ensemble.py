"""Ensemble math for multi-model predictions.

Pure pandas — no qlib imports — so it can be unit-tested without a Qlib
provider. Prediction series are indexed by (datetime, instrument).
"""

from typing import Dict, Optional

import numpy as np
import pandas as pd


def zscore_by_day(predictions: pd.Series) -> pd.Series:
    """Cross-sectionally z-score predictions within each day.

    Days where the cross-sectional std is 0 (or a single instrument) get 0
    so a degenerate day can't dominate the ensemble.
    """
    grouped = predictions.groupby(level=0)
    mean = grouped.transform("mean")
    std = grouped.transform("std")
    z = (predictions - mean) / std
    return z.where(std > 0, 0.0)


def ic_weights(ics: Dict[str, float]) -> Dict[str, float]:
    """Turn per-model validation ICs into ensemble weights.

    Negative/NaN ICs are clipped to 0 (a model that anti-predicts on
    validation shouldn't get negative weight — just drop it). If no model has
    a positive IC, fall back to equal weights.
    """
    clipped = {
        name: max(float(ic), 0.0) if ic is not None and not np.isnan(ic) else 0.0
        for name, ic in ics.items()
    }
    total = sum(clipped.values())
    if total <= 0:
        return {name: 1.0 / len(ics) for name in ics}
    return {name: value / total for name, value in clipped.items()}


def combine_predictions(
    predictions: Dict[str, pd.Series],
    weights: Optional[Dict[str, float]] = None,
) -> pd.Series:
    """Combine per-model prediction series into a single ensemble series.

    Each model's predictions are z-scored cross-sectionally per day, then
    averaged with the given weights (equal-weight when weights is None).
    Index points missing from some models use the weighted mean of the
    models that do cover them.
    """
    if not predictions:
        raise ValueError("No predictions to combine")

    names = list(predictions)
    if weights is None:
        weights = {name: 1.0 / len(names) for name in names}

    zscored = pd.DataFrame({name: zscore_by_day(predictions[name]) for name in names})
    weight_row = pd.Series({name: weights.get(name, 0.0) for name in names})

    weighted_sum = (zscored * weight_row).sum(axis=1, skipna=True)
    # Renormalize by the weight actually present at each index point so
    # partial coverage doesn't shrink the score.
    weight_present = zscored.notna().mul(weight_row).sum(axis=1)
    combined = weighted_sum / weight_present.replace(0.0, np.nan)
    return combined.dropna()


def daily_ic(predictions: pd.Series, labels: pd.Series, rank: bool = False) -> pd.Series:
    """Per-day cross-sectional correlation of predictions vs. labels.

    Pearson by default, Spearman when rank=True. Days with fewer than two
    overlapping instruments are dropped.
    """
    df = pd.DataFrame({"pred": predictions, "label": labels}).dropna()
    method = "spearman" if rank else "pearson"
    ics = df.groupby(level=0).apply(
        lambda day: day["pred"].corr(day["label"], method=method)
        if len(day) >= 2
        else np.nan
    )
    return ics.dropna()


def evaluate_predictions(predictions: pd.Series, labels: pd.Series) -> Dict[str, Optional[float]]:
    """IC / Rank IC / ICIR summary of predictions against realized labels."""
    ic_series = daily_ic(predictions, labels, rank=False)
    rank_ic_series = daily_ic(predictions, labels, rank=True)

    def _summary(series: pd.Series):
        if series.empty:
            return None, None
        mean = float(series.mean())
        std = float(series.std())
        ir = mean / std if std > 0 else None
        return mean, ir

    ic, icir = _summary(ic_series)
    rank_ic, rank_icir = _summary(rank_ic_series)
    return {
        "ic": ic,
        "icir": icir,
        "rank_ic": rank_ic,
        "rank_icir": rank_icir,
        "days": int(len(ic_series)),
    }
