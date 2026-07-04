import numpy as np
import pandas as pd
import pytest

from data_pipeline.qc import run_qc


def make_df(rows):
    return pd.DataFrame(rows, columns=[
        "instrument", "datetime", "open", "high", "low", "close", "volume", "factor"
    ])


def row(sym, day, o=10.0, h=11.0, lo=9.0, c=10.5, v=1000, f=1.0):
    return [sym, pd.Timestamp(f"2026-06-{day:02d}"), o, h, lo, c, v, f]


def test_empty_frame():
    clean, reports = run_qc(pd.DataFrame())
    assert clean.empty
    assert reports == {}


def test_clean_data_passes_through():
    df = make_df([row("AAPL", 1), row("AAPL", 2), row("MSFT", 1), row("MSFT", 2)])
    clean, reports = run_qc(df)
    assert len(clean) == 4
    assert reports["AAPL"].rows_in == 2
    assert reports["AAPL"].rows_out == 2
    assert reports["AAPL"].warnings == []


def test_duplicates_dropped_keep_last():
    d1 = row("AAPL", 1, c=10.5)
    d1_dup = row("AAPL", 1, c=99.0)
    clean, reports = run_qc(make_df([d1, d1_dup]))
    assert len(clean) == 1
    assert clean.iloc[0]["close"] == 99.0  # keep="last"
    assert reports["AAPL"].dropped_duplicates == 1


def test_nan_rows_dropped():
    bad = row("AAPL", 2)
    bad[5] = np.nan  # close
    clean, reports = run_qc(make_df([row("AAPL", 1), bad]))
    assert len(clean) == 1
    assert reports["AAPL"].dropped_nan == 1
    assert reports["AAPL"].rows_out == 1
    assert any("NaN" in w for w in reports["AAPL"].warnings)


def test_high_lt_low_dropped():
    bad = row("AAPL", 2, h=5.0, lo=9.0)
    clean, reports = run_qc(make_df([row("AAPL", 1), bad]))
    assert len(clean) == 1
    assert reports["AAPL"].dropped_bad_high_low == 1


def test_zero_volume_flagged_but_kept():
    clean, reports = run_qc(make_df([row("AAPL", 1, v=0), row("AAPL", 2)]))
    assert len(clean) == 2
    assert reports["AAPL"].zero_volume_rows == 1
    assert any("zero-volume" in w for w in reports["AAPL"].warnings)


def test_calendar_gap_detected():
    # MSFT trades on days 1-3; AAPL is missing day 2 -> one gap.
    df = make_df([
        row("AAPL", 1), row("AAPL", 3),
        row("MSFT", 1), row("MSFT", 2), row("MSFT", 3),
    ])
    clean, reports = run_qc(df)
    assert reports["AAPL"].calendar_gaps == 1
    assert reports["MSFT"].calendar_gaps == 0


def test_symbol_fully_dropped_reports_zero_out():
    bad = row("AAPL", 1)
    bad[5] = np.nan
    clean, reports = run_qc(make_df([bad, row("MSFT", 1)]))
    assert reports["AAPL"].rows_out == 0
    assert "AAPL" not in set(clean["instrument"])
