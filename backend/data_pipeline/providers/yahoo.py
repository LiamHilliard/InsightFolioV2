from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from .base import AssetClass, Provider


class YahooProvider(Provider):
    name = "yahoo"
    # BOND/COMMODITY here mean bond/commodity ETF proxies (TLT, GLD, …) and
    # REIT means listed REITs/REIT ETFs — all trade as ordinary Yahoo tickers.
    supported_asset_classes = {
        AssetClass.EQUITY,
        AssetClass.ETF,
        AssetClass.BOND,
        AssetClass.REIT,
        AssetClass.COMMODITY,
        AssetClass.INDEX,
        AssetClass.CRYPTO,
    }

    def fetch_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        start_str = start_date.isoformat()
        # yfinance treats `end` as exclusive; the Provider contract (and the
        # other providers) treat end_date as inclusive.
        end_str = (end_date + timedelta(days=1)).isoformat()

        raw = yf.download(
            symbols,
            start=start_str,
            end=end_str,
            group_by="ticker",
            auto_adjust=False,
            threads=True,
        )

        rows: list[dict] = []
        for sym in symbols:
            try:
                # group_by="ticker" yields MultiIndex columns even for a
                # single symbol on current yfinance versions.
                df = raw[sym] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue

            if df.empty or "Close" not in df.columns:
                continue
            df = df.dropna(subset=["Close"])
            if df.empty:
                continue

            for dt, row in df.iterrows():
                o, h, l, c = float(row["Open"]), float(row["High"]), float(row["Low"]), float(row["Close"])
                v = int(row["Volume"])
                rows.append({
                    "instrument": sym,
                    "datetime": pd.Timestamp(dt),
                    "open": o,
                    "high": h,
                    "low": l,
                    "close": c,
                    "volume": v,
                    "factor": 1.0,
                })

        return pd.DataFrame(rows)
