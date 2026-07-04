import os
import time
from datetime import date

import pandas as pd
import requests

from .base import AssetClass, Provider

API_BASE = "https://www.alphavantage.co/query"
# Free tier: 25 requests/day. Premium tiers scale up.
RATE_LIMIT_SECONDS = 12


class AlphaVantageProvider(Provider):
    name = "alpha_vantage"
    # BOND/COMMODITY/REIT are ETF/listed-ticker proxies served like equities.
    supported_asset_classes = {
        AssetClass.EQUITY,
        AssetClass.ETF,
        AssetClass.BOND,
        AssetClass.REIT,
        AssetClass.COMMODITY,
        AssetClass.FOREX,
        AssetClass.CRYPTO,
    }

    def __init__(self):
        self.api_key = os.environ.get("ALPHA_VANTAGE_API_KEY", "")

    def fetch_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        if not self.api_key:
            raise RuntimeError("ALPHA_VANTAGE_API_KEY not set")

        all_rows: list[dict] = []
        for i, sym in enumerate(symbols):
            if i > 0:
                time.sleep(RATE_LIMIT_SECONDS)

            rows = self._fetch_one(sym, start_date, end_date)
            all_rows.extend(rows)

        return pd.DataFrame(all_rows)

    def _fetch_one(
        self, symbol: str, start_date: date, end_date: date
    ) -> list[dict]:
        params = {
            "function": "TIME_SERIES_DAILY",
            "symbol": symbol,
            "outputsize": "full",
            "apikey": self.api_key,
        }
        resp = requests.get(API_BASE, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        ts = data.get("Time Series (Daily)", {})
        if not ts:
            return []

        rows = []
        for date_str, values in ts.items():
            dt = pd.Timestamp(date_str)
            if dt.date() < start_date or dt.date() > end_date:
                continue
            rows.append({
                "instrument": symbol,
                "datetime": dt,
                "open": float(values["1. open"]),
                "high": float(values["2. high"]),
                "low": float(values["3. low"]),
                "close": float(values["4. close"]),
                "volume": int(values["5. volume"]),
                "factor": 1.0,
            })

        return rows
