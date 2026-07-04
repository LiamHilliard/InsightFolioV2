import os
from pathlib import Path

from .providers.base import AssetClass, Provider
from .providers.yahoo import YahooProvider
from .providers.alpha_vantage import AlphaVantageProvider
from .providers.polygon import PolygonProvider
from .providers.tiingo import TiingoProvider

DEFAULT_PROVIDER_DIR = Path(__file__).resolve().parent.parent / "qlib_data"

# Provider priority per asset class.
# First available provider with a valid API key (or no key needed) wins.
# BOND/COMMODITY/REIT instruments are ETF/listed-ticker proxies (TLT, GLD,
# VNQ, …), so every equity-capable provider can serve them.
PROVIDER_CHAIN: dict[AssetClass, list[type[Provider]]] = {
    AssetClass.EQUITY: [YahooProvider, TiingoProvider, PolygonProvider, AlphaVantageProvider],
    AssetClass.ETF: [YahooProvider, TiingoProvider, PolygonProvider, AlphaVantageProvider],
    AssetClass.INDEX: [YahooProvider, PolygonProvider],
    AssetClass.CRYPTO: [YahooProvider, TiingoProvider, PolygonProvider, AlphaVantageProvider],
    AssetClass.FOREX: [PolygonProvider, AlphaVantageProvider],
    AssetClass.BOND: [YahooProvider, TiingoProvider, PolygonProvider, AlphaVantageProvider],
    AssetClass.REIT: [YahooProvider, TiingoProvider, PolygonProvider, AlphaVantageProvider],
    AssetClass.COMMODITY: [YahooProvider, TiingoProvider, PolygonProvider, AlphaVantageProvider],
}


def get_available_providers() -> list[Provider]:
    """Instantiate all providers, keep only those with valid credentials."""
    providers = []
    for cls in [YahooProvider, TiingoProvider, AlphaVantageProvider, PolygonProvider]:
        instance = cls()
        if cls == YahooProvider:
            providers.append(instance)
            continue
        # Check for API key
        key_var = {
            TiingoProvider: "TIINGO_API_KEY",
            AlphaVantageProvider: "ALPHA_VANTAGE_API_KEY",
            PolygonProvider: "POLYGON_API_KEY",
        }.get(cls, "")
        if os.environ.get(key_var):
            providers.append(instance)
    return providers


def resolve_provider(
    asset_class: AssetClass, available: list[Provider]
) -> Provider | None:
    """Pick the first available provider for the given asset class."""
    chain = PROVIDER_CHAIN.get(asset_class, [])
    available_names = {p.name for p in available}
    for cls in chain:
        if cls.name in available_names:
            for p in available:
                if p.name == cls.name and p.supports(asset_class):
                    return p
    return None
