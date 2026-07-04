"""
Ingestion orchestration: fetch (with failover) -> QC -> write SQLite + Qlib
-> record state. Used by both the CLI and the Flask app so there is exactly
one ingestion path.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from .config import DEFAULT_PROVIDER_DIR, get_available_providers
from .fetcher import fetch_with_failover
from .providers.base import AssetClass
from .qc import run_qc
from .qlib_writer import QlibWriter
from .sqlite_writer import SQLiteWriter
from .state import IngestionState

BATCH_SIZE = 30


@dataclass
class IngestionReport:
    symbols: dict[str, dict] = field(default_factory=dict)  # per-symbol details
    up_to_date: list[str] = field(default_factory=list)
    sqlite_rows: int = 0
    qlib_rows: int = 0
    prices_refreshed: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def fetched(self) -> list[str]:
        return [s for s, d in self.symbols.items() if d.get("rows")]

    @property
    def failed(self) -> list[str]:
        return [s for s, d in self.symbols.items() if d.get("status") == "failed"]

    def to_dict(self) -> dict:
        return {
            "symbols": self.symbols,
            "up_to_date": self.up_to_date,
            "fetched": self.fetched,
            "failed": self.failed,
            "sqlite_rows": self.sqlite_rows,
            "qlib_rows": self.qlib_rows,
            "prices_refreshed": self.prices_refreshed,
            "errors": self.errors,
        }


def _group_by_class(symbols: list[str], default: AssetClass,
                    asset_class_map: dict[str, AssetClass] | None
                    ) -> dict[AssetClass, list[str]]:
    """Split symbols into per-asset-class groups (default class if unmapped)."""
    if not asset_class_map:
        return {default: list(symbols)}
    groups: dict[AssetClass, list[str]] = {}
    for sym in symbols:
        groups.setdefault(asset_class_map.get(sym, default), []).append(sym)
    return groups


def _fetch_batches(symbols: list[str], start: date, end: date,
                   asset_class: AssetClass, preferred_provider: str | None,
                   report: IngestionReport, log,
                   asset_class_map: dict[str, AssetClass] | None = None
                   ) -> list[pd.DataFrame]:
    available = get_available_providers()
    frames = []
    for cls, cls_symbols in _group_by_class(symbols, asset_class, asset_class_map).items():
        for i in range(0, len(cls_symbols), BATCH_SIZE):
            batch = cls_symbols[i : i + BATCH_SIZE]
            log(f"Fetching {len(batch)} {cls.value} symbols, {start} to {end} …")
            result = fetch_with_failover(
                batch, start, end, cls, available, preferred_provider, log
            )
            report.errors.extend(result.errors)
            for sym in batch:
                entry = report.symbols.setdefault(sym, {})
                if sym in result.provider_by_symbol:
                    entry["provider"] = result.provider_by_symbol[sym]
                elif sym in result.missing:
                    entry["status"] = "failed"
            if not result.df.empty:
                frames.append(result.df)
    return frames


def _write_all(df: pd.DataFrame, provider_dir: Path, db_path,
               report: IngestionReport, refresh_prices: bool, log):
    """QC the combined frame, write both stores, and record state."""
    clean, qc_reports = run_qc(df)
    for sym, rpt in qc_reports.items():
        entry = report.symbols.setdefault(sym, {})
        entry["rows"] = rpt.rows_out
        entry["qc_warnings"] = rpt.warnings
        entry["status"] = "ok" if rpt.rows_out else "failed"
        log(f"  QC {rpt.summary()}")

    if clean.empty:
        log("Nothing to write after QC.")
        return

    sqlite_writer = SQLiteWriter(db_path)
    report.sqlite_rows = sqlite_writer.write(clean)
    log(f"SQLite: upserted {report.sqlite_rows} rows into {sqlite_writer.db_path}")

    qlib_writer = QlibWriter(provider_dir)
    qlib_writer.write(clean)
    report.qlib_rows = len(clean)
    status = qlib_writer.status()
    log(f"Qlib: {status['instruments']} instruments, "
        f"{status['trading_days']} trading days ({status['date_range']})")

    state = IngestionState(provider_dir)
    for sym, grp in clean.groupby("instrument"):
        entry = report.symbols.get(sym, {})
        state.record(
            sym,
            last_date=pd.Timestamp(grp["datetime"].max()).date(),
            provider=entry.get("provider", "unknown"),
            rows=len(grp),
            warnings=entry.get("qc_warnings", []),
        )
    state.save()

    if refresh_prices:
        report.prices_refreshed = sqlite_writer.refresh_stock_prices()
        log(f"Refreshed {report.prices_refreshed} stock prices from latest closes")


def run_ingestion(
    symbols: list[str],
    start: date,
    end: date,
    asset_class: AssetClass = AssetClass.EQUITY,
    preferred_provider: str | None = None,
    provider_dir: str | Path | None = None,
    db_path: str | Path | None = None,
    refresh_prices: bool = False,
    log=print,
    asset_class_map: dict[str, AssetClass] | None = None,
) -> IngestionReport:
    """Full-range fetch for the given symbols; writes SQLite + Qlib.

    `asset_class_map` (symbol -> AssetClass) overrides `asset_class` per
    symbol, so one run can cover a mixed universe.
    """
    provider_dir = Path(provider_dir or DEFAULT_PROVIDER_DIR)
    report = IngestionReport()

    frames = _fetch_batches(symbols, start, end, asset_class,
                            preferred_provider, report, log,
                            asset_class_map=asset_class_map)
    if not frames:
        log("No data fetched.")
        return report

    combined = pd.concat(frames, ignore_index=True)
    _write_all(combined, provider_dir, db_path, report, refresh_prices, log)
    return report


def run_update(
    symbols: list[str],
    asset_class: AssetClass = AssetClass.EQUITY,
    preferred_provider: str | None = None,
    provider_dir: str | Path | None = None,
    db_path: str | Path | None = None,
    default_years: int = 1,
    refresh_prices: bool = True,
    log=print,
    asset_class_map: dict[str, AssetClass] | None = None,
) -> IngestionReport:
    """
    Incremental update: fetch only days after each symbol's last ingested bar
    (from ingestion state, falling back to the SQLite store). Symbols with no
    history get a `default_years` backfill. `asset_class_map` overrides
    `asset_class` per symbol for mixed universes.
    """
    provider_dir = Path(provider_dir or DEFAULT_PROVIDER_DIR)
    report = IngestionReport()
    state = IngestionState(provider_dir)
    sqlite_latest = SQLiteWriter(db_path).latest_dates()
    today = date.today()

    # Group symbols by their incremental start date to batch fetches.
    groups: dict[date, list[str]] = {}
    for sym in symbols:
        last = state.last_date(sym)
        if last is None and sym in sqlite_latest:
            last = sqlite_latest[sym].date()
        start = (last + timedelta(days=1)) if last else date(
            today.year - default_years, today.month, today.day
        )
        if start > today:
            report.up_to_date.append(sym)
            report.symbols[sym] = {"status": "up_to_date"}
            continue
        groups.setdefault(start, []).append(sym)

    if not groups:
        log(f"All {len(report.up_to_date)} symbols up to date.")
        return report

    frames = []
    for start, group_syms in sorted(groups.items()):
        frames.extend(_fetch_batches(group_syms, start, today, asset_class,
                                     preferred_provider, report, log,
                                     asset_class_map=asset_class_map))

    combined = (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    )
    if combined.empty:
        # Market holiday / weekend: providers legitimately return nothing.
        log("No new data (markets may not have traded since last update).")
        for sym, entry in report.symbols.items():
            if entry.get("status") == "failed" and not report.errors:
                entry["status"] = "no_new_data"
        return report

    _write_all(combined, provider_dir, db_path, report, refresh_prices, log)
    return report
