from datetime import date

import pandas as pd

from data_pipeline import fetcher
from data_pipeline.fetcher import fetch_with_failover
from data_pipeline.providers.base import AssetClass, Provider


class FakeProvider(Provider):
    supported_asset_classes = {AssetClass.EQUITY}

    def __init__(self, name, serves=(), fail=False):
        self.name = name
        self._serves = set(serves)
        self._fail = fail
        self.calls = 0

    def fetch_ohlcv(self, symbols, start_date, end_date):
        self.calls += 1
        if self._fail:
            raise RuntimeError("boom")
        rows = [
            {"instrument": s, "datetime": pd.Timestamp("2026-06-01"),
             "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5,
             "volume": 100, "factor": 1.0}
            for s in symbols if s in self._serves
        ]
        return pd.DataFrame(rows)


def quiet(*args, **kwargs):
    pass


def test_failover_to_second_provider(monkeypatch):
    monkeypatch.setattr(fetcher, "BACKOFF_BASE_SECONDS", 0)
    p1 = FakeProvider("one", fail=True)
    p2 = FakeProvider("two", serves={"AAPL"})
    monkeypatch.setattr(fetcher, "resolve_provider", lambda ac, av: p1)

    result = fetch_with_failover(
        ["AAPL"], date(2026, 6, 1), date(2026, 6, 2),
        AssetClass.EQUITY, [p1, p2], log=quiet,
    )
    assert result.provider_by_symbol == {"AAPL": "two"}
    assert not result.missing
    assert p1.calls == fetcher.MAX_ATTEMPTS  # retried with backoff
    assert len(result.errors) == fetcher.MAX_ATTEMPTS


def test_partial_coverage_falls_through(monkeypatch):
    p1 = FakeProvider("one", serves={"AAPL"})
    p2 = FakeProvider("two", serves={"MSFT"})
    monkeypatch.setattr(fetcher, "resolve_provider", lambda ac, av: p1)

    result = fetch_with_failover(
        ["AAPL", "MSFT"], date(2026, 6, 1), date(2026, 6, 2),
        AssetClass.EQUITY, [p1, p2], log=quiet,
    )
    assert result.provider_by_symbol == {"AAPL": "one", "MSFT": "two"}
    assert set(result.df["instrument"]) == {"AAPL", "MSFT"}


def test_all_providers_fail_returns_clean_result(monkeypatch):
    monkeypatch.setattr(fetcher, "BACKOFF_BASE_SECONDS", 0)
    p1 = FakeProvider("one", fail=True)
    monkeypatch.setattr(fetcher, "resolve_provider", lambda ac, av: p1)

    result = fetch_with_failover(
        ["AAPL"], date(2026, 6, 1), date(2026, 6, 2),
        AssetClass.EQUITY, [p1], log=quiet,
    )
    assert result.df.empty
    assert result.missing == {"AAPL"}
    assert result.errors


def test_no_provider_for_asset_class():
    result = fetch_with_failover(
        ["AAPL"], date(2026, 6, 1), date(2026, 6, 2),
        AssetClass.EQUITY, [], log=quiet,
    )
    assert result.df.empty
    assert result.missing == {"AAPL"}


def test_preferred_provider_not_available():
    p1 = FakeProvider("one", serves={"AAPL"})
    result = fetch_with_failover(
        ["AAPL"], date(2026, 6, 1), date(2026, 6, 2),
        AssetClass.EQUITY, [p1], preferred_provider="tiingo", log=quiet,
    )
    assert result.df.empty
    assert "tiingo" in result.errors[0]
