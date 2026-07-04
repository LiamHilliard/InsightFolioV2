"""
Upserts pipeline OHLCV DataFrames into the Flask app's SQLite database.

Uses raw SQLAlchemy Core (no Flask import) against the same DB file the app
uses, with table definitions mirroring flask_app/app/models.py. Datetimes are
bound as Python datetime objects so the storage format matches what
Flask-SQLAlchemy writes ("YYYY-MM-DD HH:MM:SS.ffffff"), keeping the
uq_instrument_datetime constraint effective across both writers.
"""

import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    create_engine,
    func,
    select,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "flask_app" / "app.db"
BATCH_SIZE = 500

metadata = MetaData()

# Mirrors MarketData in flask_app/app/models.py — keep in sync on schema change.
market_data = Table(
    "market_data",
    metadata,
    Column("ID", Integer, primary_key=True, autoincrement=True),
    Column("DateTime", DateTime, nullable=False, index=True),
    Column("Instrument", String(10), nullable=False, index=True),
    Column("Open", Numeric(15, 4), nullable=False),
    Column("High", Numeric(15, 4), nullable=False),
    Column("Low", Numeric(15, 4), nullable=False),
    Column("Close", Numeric(15, 4), nullable=False),
    Column("Volume", BigInteger, nullable=False),
    Column("VWAP", Numeric(15, 4)),
    Column("Amount", Numeric(20, 2)),
    Column("Factor", Numeric(10, 6), default=1.0),
    Column("Turnover", Numeric(10, 6)),
    Column("FloatShares", BigInteger),
    Column("CreatedAt", DateTime),
    UniqueConstraint("Instrument", "DateTime", name="uq_instrument_datetime"),
    Index("idx_instrument_datetime", "Instrument", "DateTime"),
)

# Mirrors Stock in flask_app/app/models.py.
stocks = Table(
    "stocks",
    metadata,
    Column("StockID", Integer, primary_key=True, autoincrement=True),
    Column("Symbol", String(10), unique=True, nullable=False),
    Column("Company", String(100), nullable=False),
    Column("Sector", String(50)),
    Column("SubSector", String(50)),
    Column("Country", String(100)),
    Column("Price", Numeric(15, 2), nullable=False),
    Column("Quantity", BigInteger, default=0),
    Column("AssetClass", String(20), nullable=False, default="equity"),
    Column("ExpenseRatio", Numeric(6, 4)),
    Column("YieldPct", Numeric(6, 3)),
    Column("Duration", Numeric(6, 2)),
    Column("Category", String(50)),
    Column("LastUpdated", DateTime),
)


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    """App DB path: explicit arg > SQLALCHEMY_DATABASE_URI (sqlite) > default."""
    if db_path:
        return Path(db_path)
    uri = os.environ.get("SQLALCHEMY_DATABASE_URI", "")
    if uri.startswith("sqlite:///"):
        return Path(uri[len("sqlite:///"):])
    return DEFAULT_DB_PATH


class SQLiteWriter:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = resolve_db_path(db_path)
        self.engine = create_engine(f"sqlite:///{self.db_path}")
        # Create only the tables we own writes for if the DB is fresh;
        # existing app-created tables are left untouched (checkfirst).
        metadata.create_all(self.engine, checkfirst=True)

    # ---------- market_data ----------

    def write(self, df: pd.DataFrame) -> int:
        """Upsert an OHLCV frame into market_data. Returns rows written."""
        if df.empty:
            return 0

        now = datetime.now(timezone.utc)
        records = []
        for row in df.itertuples(index=False):
            records.append({
                "DateTime": pd.Timestamp(row.datetime).to_pydatetime(),
                "Instrument": str(row.instrument),
                "Open": float(row.open),
                "High": float(row.high),
                "Low": float(row.low),
                "Close": float(row.close),
                "Volume": int(row.volume),
                "Factor": float(getattr(row, "factor", 1.0) or 1.0),
                "CreatedAt": now,
            })

        written = 0
        with self.engine.begin() as conn:
            for i in range(0, len(records), BATCH_SIZE):
                batch = records[i : i + BATCH_SIZE]
                stmt = sqlite_insert(market_data).values(batch)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["Instrument", "DateTime"],
                    set_={
                        "Open": stmt.excluded.Open,
                        "High": stmt.excluded.High,
                        "Low": stmt.excluded.Low,
                        "Close": stmt.excluded.Close,
                        "Volume": stmt.excluded.Volume,
                        "Factor": stmt.excluded.Factor,
                    },
                )
                conn.execute(stmt)
                written += len(batch)
        return written

    def latest_dates(self) -> dict[str, datetime]:
        """Latest market_data datetime per instrument."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(
                    market_data.c.Instrument,
                    func.max(market_data.c.DateTime),
                ).group_by(market_data.c.Instrument)
            ).all()
        return {sym: dt for sym, dt in rows if dt is not None}

    # ---------- stocks ----------

    def app_symbols(self) -> list[str]:
        """Symbols in the app's stocks table (the instrument universe)."""
        with self.engine.connect() as conn:
            rows = conn.execute(select(stocks.c.Symbol).order_by(stocks.c.Symbol)).all()
        return [r[0] for r in rows]

    def app_asset_classes(self) -> dict[str, str]:
        """Symbol -> asset_class for every instrument in the stocks table."""
        with self.engine.connect() as conn:
            rows = conn.execute(select(stocks.c.Symbol, stocks.c.AssetClass)).all()
        return {sym: (ac or "equity") for sym, ac in rows}

    def refresh_stock_prices(self) -> int:
        """Set Stock.price to the latest market_data close. Returns rows updated."""
        latest = self.latest_dates()
        if not latest:
            return 0
        updated = 0
        with self.engine.begin() as conn:
            for sym, dt in latest.items():
                close = conn.execute(
                    select(market_data.c.Close).where(
                        market_data.c.Instrument == sym,
                        market_data.c.DateTime == dt,
                    )
                ).scalar()
                if close is None:
                    continue
                result = conn.execute(
                    stocks.update()
                    .where(stocks.c.Symbol == sym)
                    .values(Price=close, LastUpdated=datetime.now(timezone.utc))
                )
                updated += result.rowcount
        return updated

    def add_stock(self, symbol: str, company: str, sector: str | None = None,
                  sub_sector: str | None = None, country: str | None = None,
                  price: float = 0.0, asset_class: str = "equity",
                  expense_ratio: float | None = None,
                  yield_pct: float | None = None,
                  duration: float | None = None,
                  category: str | None = None) -> bool:
        """Insert a stocks row if the symbol isn't already present."""
        with self.engine.begin() as conn:
            exists = conn.execute(
                select(stocks.c.StockID).where(stocks.c.Symbol == symbol)
            ).scalar()
            if exists:
                return False
            conn.execute(stocks.insert().values(
                Symbol=symbol, Company=company, Sector=sector,
                SubSector=sub_sector, Country=country, Price=price,
                Quantity=0, AssetClass=asset_class, ExpenseRatio=expense_ratio,
                YieldPct=yield_pct, Duration=duration, Category=category,
                LastUpdated=datetime.now(timezone.utc),
            ))
        return True

    def remove_stock(self, symbol: str, drop_market_data: bool = True) -> bool:
        """Delete a stocks row (and optionally its market_data history)."""
        with self.engine.begin() as conn:
            result = conn.execute(stocks.delete().where(stocks.c.Symbol == symbol))
            if drop_market_data:
                conn.execute(
                    market_data.delete().where(market_data.c.Instrument == symbol)
                )
        return result.rowcount > 0
