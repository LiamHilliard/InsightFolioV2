"""
Data ingestion pipeline CLI.

Usage:
    # Fetch 5 years of equity data for specific symbols
    python -m data_pipeline fetch --symbols AAPL,MSFT,GOOGL --years 5

    # Fetch all instruments known to the app (stocks table in the app DB)
    python -m data_pipeline fetch --from-app --years 5

    # Incremental update (only fetch new days since last run)
    python -m data_pipeline update --from-app

    # Show ingestion state and provider status
    python -m data_pipeline status

    # Add/remove instruments (metadata lookup + history backfill)
    python -m data_pipeline manage add NVDA
    python -m data_pipeline manage remove NVDA
    python -m data_pipeline manage list

    # Fetch with a specific provider
    python -m data_pipeline fetch --symbols AAPL --years 5 --provider tiingo

    # Fetch different asset classes
    python -m data_pipeline fetch --symbols BTC-USD,ETH-USD --asset-class crypto --years 3

Every fetch/update writes BOTH the app's SQLite market_data table and the
Qlib binary provider directory.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .config import DEFAULT_PROVIDER_DIR, get_available_providers
from .pipeline import run_ingestion, run_update
from .providers.base import AssetClass
from .qlib_writer import QlibWriter
from .sqlite_writer import SQLiteWriter
from .state import IngestionState

STOCKS_JSON = Path(__file__).resolve().parent.parent / "flask_app" / "data" / "stocks.json"


def load_app_symbols(db_path=None) -> list[str]:
    """Instrument universe: the app DB's stocks table, else bundled stocks.json."""
    try:
        symbols = SQLiteWriter(db_path).app_symbols()
        if symbols:
            return symbols
    except Exception as e:
        print(f"Could not read symbols from app DB ({e}); falling back to stocks.json")
    with open(STOCKS_JSON) as f:
        return [s["symbol"] for s in json.load(f)]


def load_app_asset_classes(db_path=None) -> dict[str, AssetClass]:
    """Symbol -> AssetClass from the app DB (else stocks.json); best effort."""
    raw: dict[str, str] = {}
    try:
        raw = SQLiteWriter(db_path).app_asset_classes()
    except Exception as e:
        print(f"Could not read asset classes from app DB ({e}); trying stocks.json")
    if not raw:
        try:
            with open(STOCKS_JSON) as f:
                raw = {s["symbol"]: s.get("asset_class", "equity") for s in json.load(f)}
        except Exception:
            return {}
    result = {}
    for sym, value in raw.items():
        try:
            result[sym] = AssetClass(value)
        except ValueError:
            result[sym] = AssetClass.EQUITY
    return result


def resolve_symbols(args) -> list[str]:
    if args.from_app:
        return load_app_symbols()
    if args.symbols:
        return [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    return []


def resolve_asset_class_map(args) -> dict[str, AssetClass] | None:
    """Per-symbol classes for --from-app runs (explicit --symbols keep the flag)."""
    return load_app_asset_classes() if args.from_app else None


def print_report(report):
    if report.failed:
        print(f"\nFailed symbols: {', '.join(sorted(report.failed))}")
    if report.errors:
        print("Errors encountered:")
        for err in report.errors:
            print(f"  - {err}")


def cmd_fetch(args):
    symbols = resolve_symbols(args)
    if not symbols:
        print("Specify --symbols or --from-app")
        sys.exit(1)

    asset_class = AssetClass(args.asset_class)
    end = date.today()
    start = date(end.year - args.years, end.month, end.day)

    print(f"Available providers: {[p.name for p in get_available_providers()]}")
    print(f"Fetching {asset_class.value} data: {len(symbols)} symbols, "
          f"{start} to {end} ({args.years} years)")

    report = run_ingestion(
        symbols, start, end, asset_class,
        preferred_provider=args.provider, provider_dir=args.output,
        asset_class_map=resolve_asset_class_map(args),
    )
    print_report(report)


def cmd_update(args):
    symbols = resolve_symbols(args)
    if not symbols:
        symbols = sorted(QlibWriter(args.output).existing_instruments())
    if not symbols:
        print("No instruments to update. Use 'fetch' first or specify --symbols.")
        return

    asset_class = AssetClass(args.asset_class)
    print(f"Incremental update: {len(symbols)} symbols")

    report = run_update(
        symbols, asset_class,
        preferred_provider=args.provider, provider_dir=args.output,
        asset_class_map=resolve_asset_class_map(args),
    )
    if report.up_to_date:
        print(f"Up to date: {len(report.up_to_date)} symbols")
    print_report(report)


def cmd_status(args):
    writer = QlibWriter(args.output)
    status = writer.status()

    if status["trading_days"] == 0:
        print("Qlib provider is empty. Run 'fetch' to populate it.")
    else:
        print(f"Qlib provider: {status['provider_dir']}")
        print(f"Trading days: {status['trading_days']}")
        print(f"Date range: {status['date_range']}")
        print(f"Instruments: {status['instruments']}")

    sqlite_writer = SQLiteWriter()
    latest = sqlite_writer.latest_dates()
    print(f"\nSQLite ({sqlite_writer.db_path}): {len(latest)} instruments with market data")

    state = IngestionState(args.output).all()
    if state:
        print(f"\nIngestion state ({len(state)} symbols):")
        print(f"{'symbol':<10} {'last date':<12} {'provider':<14} {'rows':>6}  warnings")
        for sym in sorted(state):
            e = state[sym]
            warns = "; ".join(e.get("warnings", [])) or "-"
            print(f"{sym:<10} {e.get('last_date') or '-':<12} "
                  f"{e.get('provider', '-'):<14} {e.get('rows', 0):>6}  {warns}")
    else:
        print("\nNo ingestion state recorded yet (run fetch/update).")

    print(f"\nAvailable providers: {[p.name for p in get_available_providers()]}")


def cmd_manage(args):
    writer = SQLiteWriter()

    if args.action == "list":
        symbols = writer.app_symbols()
        latest = writer.latest_dates()
        print(f"{len(symbols)} instruments in app DB:")
        for sym in symbols:
            last = latest.get(sym)
            print(f"  {sym:<10} last bar: {last.date() if last else 'no data'}")
        return

    symbol = args.symbol.upper() if args.symbol else None
    if not symbol:
        print("Specify a symbol: manage add|remove SYMBOL")
        sys.exit(1)

    if args.action == "add":
        meta = _lookup_metadata(symbol)
        created = writer.add_stock(
            symbol,
            company=meta.get("name") or symbol,
            sector=meta.get("sector"),
            sub_sector=meta.get("industry"),
            country=meta.get("country"),
            asset_class=args.asset_class,
            expense_ratio=meta.get("expense_ratio"),
            yield_pct=meta.get("yield_pct"),
            category=meta.get("category"),
        )
        print(f"{'Added' if created else 'Already present:'} {symbol} "
              f"({meta.get('name') or 'no metadata'}, {args.asset_class})")

        print(f"Backfilling {args.years} years of history …")
        end = date.today()
        start = date(end.year - args.years, end.month, end.day)
        report = run_ingestion(
            [symbol], start, end, AssetClass(args.asset_class),
            provider_dir=args.output, refresh_prices=True,
        )
        print_report(report)

    elif args.action == "remove":
        removed = writer.remove_stock(symbol, drop_market_data=not args.keep_data)
        state = IngestionState(args.output)
        if state.remove(symbol):
            state.save()
        if removed:
            print(f"Removed {symbol} from stocks"
                  + ("" if args.keep_data else " and deleted its market data"))
        else:
            print(f"{symbol} not found in stocks table")


def _lookup_metadata(symbol: str) -> dict:
    """Best-effort instrument metadata from Yahoo Finance."""
    try:
        import yfinance as yf
        info = yf.Ticker(symbol).info or {}
        # Fund fields are absent for plain equities. Yahoo mixes units across
        # fields/versions (fraction 0.0009 vs percent 0.09); ratios/yields
        # under 2% of NAV are far more common than >2%, so treat tiny values
        # as fractions.
        def _as_pct(value):
            if not value:
                return None
            return round(value * 100 if value < 0.02 else value, 4)

        return {
            "name": info.get("longName") or info.get("shortName"),
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "country": info.get("country"),
            "category": info.get("category"),
            "expense_ratio": _as_pct(info.get("netExpenseRatio") or info.get("annualReportExpenseRatio")),
            "yield_pct": _as_pct(info.get("yield") or info.get("dividendYield")),
        }
    except Exception as e:
        print(f"  Metadata lookup failed for {symbol}: {e}")
        return {}


def main():
    parser = argparse.ArgumentParser(description="InsightFolio data ingestion pipeline")
    parser.add_argument(
        "--output", "-o",
        default=str(DEFAULT_PROVIDER_DIR),
        help=f"Qlib provider directory (default: {DEFAULT_PROVIDER_DIR})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # fetch
    fetch_p = sub.add_parser("fetch", help="Fetch historical data")
    fetch_p.add_argument("--symbols", "-s", help="Comma-separated symbols")
    fetch_p.add_argument("--from-app", action="store_true",
                         help="Use symbols from the app DB stocks table")
    fetch_p.add_argument("--years", "-y", type=int, default=5, help="Years of history (default: 5)")
    fetch_p.add_argument("--asset-class", "-a", default="equity",
                         choices=[ac.value for ac in AssetClass])
    fetch_p.add_argument("--provider", "-p", help="Force a specific provider")

    # update
    update_p = sub.add_parser("update", help="Incremental update (fetch only new days)")
    update_p.add_argument("--symbols", "-s", help="Comma-separated symbols")
    update_p.add_argument("--from-app", action="store_true",
                          help="Use symbols from the app DB stocks table")
    update_p.add_argument("--asset-class", "-a", default="equity",
                          choices=[ac.value for ac in AssetClass])
    update_p.add_argument("--provider", "-p", help="Force a specific provider")

    # status
    sub.add_parser("status", help="Show ingestion state and provider status")

    # manage
    manage_p = sub.add_parser("manage", help="Add/remove instruments in the app DB")
    manage_p.add_argument("action", choices=["add", "remove", "list"])
    manage_p.add_argument("symbol", nargs="?", help="Instrument symbol")
    manage_p.add_argument("--asset-class", "-a", default="equity",
                          choices=[ac.value for ac in AssetClass])
    manage_p.add_argument("--years", "-y", type=int, default=5,
                          help="Years of history to backfill on add (default: 5)")
    manage_p.add_argument("--keep-data", action="store_true",
                          help="On remove, keep market_data history")

    args = parser.parse_args()
    {
        "fetch": cmd_fetch,
        "update": cmd_update,
        "status": cmd_status,
        "manage": cmd_manage,
    }[args.command](args)


if __name__ == "__main__":
    main()
