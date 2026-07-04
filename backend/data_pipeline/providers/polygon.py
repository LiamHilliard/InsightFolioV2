import os
import time
from datetime import date, timedelta

import pandas as pd
import requests

from .base import AssetClass, Provider

API_BASE = "https://api.polygon.io"
# Free tier: 5 calls/min. Paid tiers are much higher.
RATE_LIMIT_SECONDS = 12


class PolygonProvider(Provider):
    name = "polygon"
    supported_asset_classes = {
        AssetClass.EQUITY,
        AssetClass.ETF,
        AssetClass.INDEX,
        AssetClass.FOREX,
        AssetClass.CRYPTO,
        AssetClass.BOND,
        AssetClass.REIT,
        AssetClass.COMMODITY,
    }

    def __init__(self):
        self.api_key = os.environ.get("POLYGON_API_KEY", "")

    def fetch_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        if not self.api_key:
            raise RuntimeError("POLYGON_API_KEY not set")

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
        url = f"{API_BASE}/v2/aggs/ticker/{symbol}/range/1/day/{start_date}/{end_date}"
        params = {
            "adjusted": "true",
            "sort": "asc",
            "limit": 50000,
            "apiKey": self.api_key,
        }

        rows: list[dict] = []
        while url:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()

            for bar in data.get("results", []):
                dt = pd.Timestamp(bar["t"], unit="ms")
                rows.append({
                    "instrument": symbol,
                    "datetime": dt.normalize(),
                    "open": float(bar["o"]),
                    "high": float(bar["h"]),
                    "low": float(bar["l"]),
                    "close": float(bar["c"]),
                    "volume": int(bar["v"]),
                    "factor": 1.0,
                })

            url = data.get("next_url")
            params = {"apiKey": self.api_key} if url else {}

        return rows
