"""
Data-quality gate applied to fetched OHLCV frames before writing.

Rules:
    - Drop duplicate (instrument, datetime) rows (keep last).
    - Drop rows with NaN in any of open/high/low/close/volume.
    - Drop rows where high < low (corrupt bar).
    - Flag (but keep) zero-volume rows — legitimate on thinly traded days.
    - Detect calendar gaps: dates other instruments in the batch traded on
      but this one is missing, within the instrument's own date range.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

OHLCV_COLS = ["open", "high", "low", "close", "volume"]


@dataclass
class QCReport:
    symbol: str
    rows_in: int = 0
    rows_out: int = 0
    dropped_duplicates: int = 0
    dropped_nan: int = 0
    dropped_bad_high_low: int = 0
    zero_volume_rows: int = 0
    calendar_gaps: int = 0
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"{self.symbol}: {self.rows_in} in -> {self.rows_out} out"]
        if self.dropped_duplicates:
            parts.append(f"{self.dropped_duplicates} dupes dropped")
        if self.dropped_nan:
            parts.append(f"{self.dropped_nan} NaN rows dropped")
        if self.dropped_bad_high_low:
            parts.append(f"{self.dropped_bad_high_low} high<low rows dropped")
        if self.zero_volume_rows:
            parts.append(f"{self.zero_volume_rows} zero-volume rows flagged")
        if self.calendar_gaps:
            parts.append(f"{self.calendar_gaps} calendar gaps")
        return ", ".join(parts)


def run_qc(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, QCReport]]:
    """
    Clean a fetched OHLCV DataFrame and produce a per-symbol QC report.

    Expects columns: instrument, datetime, open, high, low, close, volume
    (factor optional). Returns (clean_df, {symbol: QCReport}).
    """
    if df.empty:
        return df, {}

    df = df.copy()
    df["datetime"] = pd.to_datetime(df["datetime"])

    rows_in = df.groupby("instrument").size().to_dict()
    reports = {sym: QCReport(symbol=sym, rows_in=n) for sym, n in rows_in.items()}

    # 1. Dedupe (instrument, datetime)
    before = df.groupby("instrument").size()
    df = df.sort_values(["instrument", "datetime"]).drop_duplicates(
        subset=["instrument", "datetime"], keep="last"
    )
    after = df.groupby("instrument").size()
    for sym, rpt in reports.items():
        rpt.dropped_duplicates = int(before.get(sym, 0) - after.get(sym, 0))

    # 2. Drop NaN OHLCV rows
    nan_mask = df[OHLCV_COLS].isna().any(axis=1)
    for sym, n in df.loc[nan_mask].groupby("instrument").size().items():
        reports[sym].dropped_nan = int(n)
    df = df.loc[~nan_mask]

    # 3. Drop corrupt bars (high < low)
    bad_hl = df["high"] < df["low"]
    for sym, n in df.loc[bad_hl].groupby("instrument").size().items():
        reports[sym].dropped_bad_high_low = int(n)
    df = df.loc[~bad_hl]

    # 4. Flag zero-volume rows (kept)
    zero_vol = df["volume"] <= 0
    for sym, n in df.loc[zero_vol].groupby("instrument").size().items():
        reports[sym].zero_volume_rows = int(n)

    # 5. Calendar gaps: use the union of dates across the batch as the
    #    trading calendar; a gap is a calendar date inside the symbol's own
    #    [min, max] range with no row.
    calendar = np.sort(df["datetime"].unique())
    for sym, grp in df.groupby("instrument"):
        sym_dates = set(grp["datetime"])
        lo, hi = grp["datetime"].min(), grp["datetime"].max()
        expected = [d for d in calendar if lo <= d <= hi]
        gaps = len(expected) - len(sym_dates & set(expected))
        reports[sym].calendar_gaps = gaps
        if gaps:
            reports[sym].warnings.append(f"{gaps} missing trading days in range")

    for sym, n in df.groupby("instrument").size().items():
        reports[sym].rows_out = int(n)
        rpt = reports[sym]
        if rpt.dropped_nan:
            rpt.warnings.append(f"{rpt.dropped_nan} NaN rows dropped")
        if rpt.dropped_bad_high_low:
            rpt.warnings.append(f"{rpt.dropped_bad_high_low} corrupt high<low rows dropped")
        if rpt.zero_volume_rows:
            rpt.warnings.append(f"{rpt.zero_volume_rows} zero-volume rows")

    # Symbols whose every row was dropped still need rows_out=0 (default).
    return df.reset_index(drop=True), reports
