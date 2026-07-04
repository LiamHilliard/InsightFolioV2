import os
import time
from datetime import date

import pandas as pd
import requests

from .base import AssetClass, Provider

API_BASE = "https://api.tiingo.com"
RATE_LIMIT_SECONDS = 1  # Tiingo is generous with rate limits


class TiingoProvider(Provider):
    name = "tiingo"
    # BOND/COMMODITY/REIT are ETF/listed-ticker proxies served like equities.
    supported_asset_classes = {
        AssetClass.EQUITY,
        AssetClass.ETF,
        AssetClass.BOND,
        AssetClass.REIT,
        AssetClass.COMMODITY,
        AssetClass.CRYPTO,
    }

    def __init__(self):
        self.api_key = os.environ.get("TIINGO_API_KEY", "")

    def fetch_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        if not self.api_key:
            raise RuntimeError("TIINGO_API_KEY not set")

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
        headers = {"Content-Type": "application/json", "Authorization": f"Token {self.api_key}"}
        url = f"{API_BASE}/tiingo/daily/{symbol}/prices"
        params = {
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
        }

        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        rows = []
        for bar in data:
            dt = pd.Timestamp(bar["date"])
            adj_factor = float(bar["adjClose"]) / float(bar["close"]) if bar["close"] else 1.0
            rows.append({
                "instrument": symbol,
                "datetime": dt.normalize(),
                "open": float(bar["adjOpen"]),
                "high": float(bar["adjHigh"]),
                "low": float(bar["adjLow"]),
                "close": float(bar["adjClose"]),
                "volume": int(bar["adjVolume"]),
                "factor": adj_factor,
            })

        return rows
