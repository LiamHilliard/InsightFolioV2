"""
Provider failover for OHLCV fetches.

Tries the provider chain for the asset class in priority order; each provider
gets retries with exponential backoff. Symbols a provider couldn't serve fall
through to the next provider that supports the asset class. Tracks which
provider served each symbol.
"""

import time
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from .config import resolve_provider
from .providers.base import AssetClass, Provider

MAX_ATTEMPTS = 3
BACKOFF_BASE_SECONDS = 1.0


@dataclass
class FetchResult:
    df: pd.DataFrame = field(default_factory=pd.DataFrame)
    provider_by_symbol: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    missing: set[str] = field(default_factory=set)


def _fetch_with_retry(provider: Provider, symbols: list[str], start: date,
                      end: date, errors: list[str],
                      log=print) -> pd.DataFrame:
    """Call one provider with exponential-backoff retries."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return provider.fetch_ohlcv(symbols, start, end)
        except Exception as e:
            msg = f"{provider.name} attempt {attempt}/{MAX_ATTEMPTS} failed: {e}"
            log(f"  {msg}")
            errors.append(msg)
            if attempt < MAX_ATTEMPTS:
                time.sleep(BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
    return pd.DataFrame()


def fetch_with_failover(
    symbols: list[str],
    start: date,
    end: date,
    asset_class: AssetClass,
    available_providers: list[Provider],
    preferred_provider: str | None = None,
    log=print,
) -> FetchResult:
    """
    Fetch OHLCV for symbols, falling through providers on failure or partial
    coverage. Returns the combined frame plus which provider served each symbol.
    """
    result = FetchResult()

    if preferred_provider:
        providers = [p for p in available_providers if p.name == preferred_provider]
        if not providers:
            result.errors.append(
                f"Provider '{preferred_provider}' not available. Check API key."
            )
            log(f"  {result.errors[-1]}")
            result.missing = set(symbols)
            return result
    else:
        primary = resolve_provider(asset_class, available_providers)
        if not primary:
            result.errors.append(f"No provider available for {asset_class.value}")
            log(f"  {result.errors[-1]}")
            result.missing = set(symbols)
            return result
        providers = [primary] + [
            p for p in available_providers
            if p.name != primary.name and p.supports(asset_class)
        ]

    remaining = list(symbols)
    frames: list[pd.DataFrame] = []

    for provider in providers:
        if not remaining:
            break
        log(f"  Trying {provider.name} for {len(remaining)} symbols …")
        df = _fetch_with_retry(provider, remaining, start, end, result.errors, log)
        if df.empty:
            continue
        served = sorted(set(df["instrument"].unique()) & set(remaining))
        if not served:
            continue
        frames.append(df[df["instrument"].isin(served)])
        for sym in served:
            result.provider_by_symbol[sym] = provider.name
        remaining = [s for s in remaining if s not in served]
        if remaining:
            log(f"  {provider.name}: served {len(served)}, "
                f"still missing: {sorted(remaining)}")

    if remaining:
        log(f"  Unfetched after all providers: {sorted(remaining)}")
    result.missing = set(remaining)
    result.df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return result
