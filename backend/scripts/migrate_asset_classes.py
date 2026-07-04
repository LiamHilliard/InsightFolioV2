"""Add asset-class columns (AssetClass, ExpenseRatio, YieldPct, Duration,
Category) to stocks, then sync per-symbol values from data/stocks.json.

Idempotent: skips columns that already exist and re-syncing is harmless.
Fresh databases get the columns from db.create_all(), so this is only needed
for existing dev DBs. New instruments themselves come from POST /seed_database
(seed.py only inserts symbols that are missing).

Usage: venv/bin/python scripts/migrate_asset_classes.py [path/to/app.db]
"""

import json
import sqlite3
import sys
from pathlib import Path

FLASK_APP_DIR = Path(__file__).resolve().parent.parent / "flask_app"
DEFAULT_DB = FLASK_APP_DIR / "app.db"
STOCKS_JSON = FLASK_APP_DIR / "data" / "stocks.json"

NEW_COLUMNS = {
    "AssetClass": "VARCHAR(20) NOT NULL DEFAULT 'equity'",
    "ExpenseRatio": "NUMERIC(6, 4)",
    "YieldPct": "NUMERIC(6, 3)",
    "Duration": "NUMERIC(6, 2)",
    "Category": "VARCHAR(50)",
}


def migrate(db_path: Path) -> None:
    if not db_path.exists():
        print(f"No database at {db_path}; nothing to migrate (create_all will build the full schema).")
        return

    conn = sqlite3.connect(db_path)
    try:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(stocks)")}
        if not existing:
            print("No stocks table yet; nothing to migrate.")
            return
        for column, ddl_type in NEW_COLUMNS.items():
            if column in existing:
                print(f"stocks.{column} already exists; skipping.")
                continue
            conn.execute(f'ALTER TABLE stocks ADD COLUMN "{column}" {ddl_type}')
            print(f"Added stocks.{column} ({ddl_type}).")

        # Sync class metadata from the seed file for symbols already in the DB.
        if STOCKS_JSON.exists():
            synced = 0
            for s in json.loads(STOCKS_JSON.read_text()):
                cur = conn.execute(
                    'UPDATE stocks SET "AssetClass" = ?, "ExpenseRatio" = ?, '
                    '"YieldPct" = ?, "Duration" = ?, "Category" = ? WHERE "Symbol" = ?',
                    (
                        s.get("asset_class", "equity"),
                        s.get("expense_ratio"),
                        s.get("yield_pct"),
                        s.get("duration"),
                        s.get("category"),
                        s["symbol"],
                    ),
                )
                synced += cur.rowcount
            print(f"Synced asset-class metadata from stocks.json for {synced} rows.")

        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DB
    migrate(db)
