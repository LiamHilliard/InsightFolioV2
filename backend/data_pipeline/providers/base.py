from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from enum import Enum

import pandas as pd


class AssetClass(Enum):
    EQUITY = "equity"
    ETF = "etf"
    BOND = "bond"
    REIT = "reit"
    FOREX = "forex"
    CRYPTO = "crypto"
    COMMODITY = "commodity"
    INDEX = "index"


@dataclass
class Instrument:
    symbol: str
    asset_class: AssetClass
    name: str = ""
    exchange: str = ""


class Provider(ABC):
    """Base class for market data providers."""

    name: str
    supported_asset_classes: set[AssetClass]

    @abstractmethod
    def fetch_ohlcv(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        """
        Fetch OHLCV data for the given symbols and date range.
        Both start_date and end_date are inclusive.

        Must return a DataFrame with columns:
            instrument, datetime, open, high, low, close, volume, factor
        Where:
            - instrument: str (ticker symbol)
            - datetime: pd.Timestamp
            - open/high/low/close: float
            - volume: int
            - factor: float (adjustment factor, 1.0 if not applicable)
        """

    def supports(self, asset_class: AssetClass) -> bool:
        return asset_class in self.supported_asset_classes
