from data_pipeline.pipeline import _group_by_class
from data_pipeline.config import PROVIDER_CHAIN, get_available_providers, resolve_provider
from data_pipeline.providers.base import AssetClass


def test_group_by_class_without_map_uses_default():
    groups = _group_by_class(["AAPL", "MSFT"], AssetClass.EQUITY, None)
    assert groups == {AssetClass.EQUITY: ["AAPL", "MSFT"]}


def test_group_by_class_splits_mixed_universe():
    class_map = {
        "AAPL": AssetClass.EQUITY,
        "AGG": AssetClass.BOND,
        "GLD": AssetClass.COMMODITY,
        "VNQ": AssetClass.REIT,
    }
    groups = _group_by_class(["AAPL", "AGG", "GLD", "VNQ", "UNKNOWN"],
                             AssetClass.EQUITY, class_map)
    assert groups[AssetClass.EQUITY] == ["AAPL", "UNKNOWN"]  # unmapped -> default
    assert groups[AssetClass.BOND] == ["AGG"]
    assert groups[AssetClass.COMMODITY] == ["GLD"]
    assert groups[AssetClass.REIT] == ["VNQ"]


def test_every_app_asset_class_has_a_provider_chain():
    # Every class the app seeds instruments for must be fetchable.
    for cls in (AssetClass.EQUITY, AssetClass.ETF, AssetClass.BOND,
                AssetClass.REIT, AssetClass.COMMODITY, AssetClass.CRYPTO):
        assert PROVIDER_CHAIN.get(cls), f"no provider chain for {cls}"


def test_yahoo_serves_etf_proxy_classes_without_api_keys(monkeypatch):
    # With no API keys set, the free Yahoo provider must still cover the
    # bond/commodity/REIT ETF proxies.
    for var in ("TIINGO_API_KEY", "ALPHA_VANTAGE_API_KEY", "POLYGON_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    available = get_available_providers()
    for cls in (AssetClass.BOND, AssetClass.REIT, AssetClass.COMMODITY):
        provider = resolve_provider(cls, available)
        assert provider is not None and provider.name == "yahoo"
