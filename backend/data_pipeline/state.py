"""
Per-symbol ingestion state, persisted as JSON next to the Qlib provider data.

Tracks, per symbol: last ingested bar date, provider that served the last
fetch, rows written, QC warnings, and run timestamp. `update` uses this to
compute incremental fetch ranges; `status` reports it.
"""

import json
from datetime import date, datetime, timezone
from pathlib import Path

STATE_FILENAME = "ingestion_state.json"


class IngestionState:
    def __init__(self, provider_dir: str | Path):
        self.path = Path(provider_dir) / STATE_FILENAME
        self._data: dict[str, dict] = {}
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text())
            except (json.JSONDecodeError, OSError):
                self._data = {}

    def get(self, symbol: str) -> dict | None:
        return self._data.get(symbol)

    def last_date(self, symbol: str) -> date | None:
        entry = self._data.get(symbol)
        if not entry or not entry.get("last_date"):
            return None
        return date.fromisoformat(entry["last_date"])

    def record(self, symbol: str, last_date: date | None, provider: str,
               rows: int, warnings: list[str] | None = None):
        prev = self._data.get(symbol, {})
        prev_last = prev.get("last_date")
        new_last = last_date.isoformat() if last_date else prev_last
        if prev_last and new_last and new_last < prev_last:
            new_last = prev_last
        self._data[symbol] = {
            "last_date": new_last,
            "provider": provider,
            "rows": rows,
            "warnings": warnings or [],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    def remove(self, symbol: str) -> bool:
        return self._data.pop(symbol, None) is not None

    def all(self) -> dict[str, dict]:
        return dict(self._data)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data, indent=2, sort_keys=True) + "\n")
