from datetime import datetime

import pandas as pd
import pytest

from data_pipeline.sqlite_writer import SQLiteWriter


@pytest.fixture
def writer(tmp_path):
    return SQLiteWriter(tmp_path / "test.db")


def ohlcv(sym, day, close=10.5, volume=1000):
    return {
        "instrument": sym,
        "datetime": pd.Timestamp(f"2026-06-{day:02d}"),
        "open": 10.0,
        "high": 11.0,
        "low": 9.0,
        "close": close,
        "volume": volume,
        "factor": 1.0,
    }


def test_write_empty(writer):
    assert writer.write(pd.DataFrame()) == 0


def test_write_and_read_back(writer):
    df = pd.DataFrame([ohlcv("AAPL", 1), ohlcv("AAPL", 2), ohlcv("MSFT", 1)])
    assert writer.write(df) == 3
    latest = writer.latest_dates()
    assert latest["AAPL"] == datetime(2026, 6, 2)
    assert latest["MSFT"] == datetime(2026, 6, 1)


def test_upsert_is_idempotent(writer):
    df = pd.DataFrame([ohlcv("AAPL", 1), ohlcv("AAPL", 2)])
    writer.write(df)
    writer.write(df)  # second write must not violate uq_instrument_datetime
    with writer.engine.connect() as conn:
        count = conn.exec_driver_sql("SELECT COUNT(*) FROM market_data").scalar()
    assert count == 2


def test_upsert_updates_existing_row(writer):
    writer.write(pd.DataFrame([ohlcv("AAPL", 1, close=10.5)]))
    writer.write(pd.DataFrame([ohlcv("AAPL", 1, close=42.0)]))
    with writer.engine.connect() as conn:
        rows = conn.exec_driver_sql(
            'SELECT "Close", COUNT(*) OVER () FROM market_data'
        ).fetchone()
    assert float(rows[0]) == 42.0
    assert rows[1] == 1


def test_add_and_remove_stock(writer):
    assert writer.add_stock("NVDA", company="NVIDIA Corp", sector="Technology")
    assert not writer.add_stock("NVDA", company="dupe")  # already present
    assert writer.app_symbols() == ["NVDA"]
    assert writer.app_asset_classes() == {"NVDA": "equity"}

    writer.write(pd.DataFrame([ohlcv("NVDA", 1)]))
    assert writer.remove_stock("NVDA")
    assert writer.app_symbols() == []
    assert writer.latest_dates() == {}  # history removed too


def test_remove_missing_stock(writer):
    assert not writer.remove_stock("NOPE")


def test_add_stock_with_asset_class_fields(writer):
    assert writer.add_stock(
        "AGG", company="iShares Core U.S. Aggregate Bond ETF",
        asset_class="bond", expense_ratio=0.03, yield_pct=4.5,
        duration=6.0, category="Aggregate",
    )
    assert writer.app_asset_classes() == {"AGG": "bond"}
    with writer.engine.connect() as conn:
        row = conn.exec_driver_sql(
            'SELECT "AssetClass", "ExpenseRatio", "YieldPct", "Duration", "Category" '
            "FROM stocks WHERE \"Symbol\" = 'AGG'"
        ).fetchone()
    assert row[0] == "bond"
    assert float(row[1]) == 0.03
    assert float(row[2]) == 4.5
    assert float(row[3]) == 6.0
    assert row[4] == "Aggregate"


def test_refresh_stock_prices(writer):
    writer.add_stock("AAPL", company="Apple Inc")
    writer.write(pd.DataFrame([
        ohlcv("AAPL", 1, close=10.0),
        ohlcv("AAPL", 2, close=123.45),
    ]))
    assert writer.refresh_stock_prices() == 1
    with writer.engine.connect() as conn:
        price = conn.exec_driver_sql(
            "SELECT \"Price\" FROM stocks WHERE \"Symbol\" = 'AAPL'"
        ).scalar()
    assert float(price) == 123.45


def test_datetime_format_matches_flask_sqlalchemy(writer):
    """Stored DateTime text must match Flask-SQLAlchemy's format so the
    unique constraint dedupes across both writers."""
    writer.write(pd.DataFrame([ohlcv("AAPL", 1)]))
    with writer.engine.connect() as conn:
        raw = conn.exec_driver_sql('SELECT "DateTime" FROM market_data').scalar()
    assert raw == "2026-06-01 00:00:00.000000"
