"""Add score-provenance columns (ModelName, TrainStart, TrainEnd, CreatedAt) to scores.

Idempotent: skips columns that already exist. Fresh databases get the columns
from db.create_all(), so this is only needed for existing dev DBs.

Usage: venv/bin/python scripts/migrate_score_provenance.py [path/to/app.db]
"""

import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "flask_app" / "app.db"

NEW_COLUMNS = {
    "ModelName": "VARCHAR(50)",
    "TrainStart": "DATE",
    "TrainEnd": "DATE",
    "CreatedAt": "DATETIME",
}


def migrate(db_path: Path) -> None:
    if not db_path.exists():
        print(f"No database at {db_path}; nothing to migrate (create_all will build the full schema).")
        return

    conn = sqlite3.connect(db_path)
    try:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(scores)")}
        if not existing:
            print("No scores table yet; nothing to migrate.")
            return
        for column, ddl_type in NEW_COLUMNS.items():
            if column in existing:
                print(f"scores.{column} already exists; skipping.")
                continue
            conn.execute(f'ALTER TABLE scores ADD COLUMN "{column}" {ddl_type}')
            print(f"Added scores.{column} ({ddl_type}).")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DB
    migrate(db)
