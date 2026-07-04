"""
Incremental writer for Qlib's binary provider format.

Provider layout:
    provider_uri/
        calendars/day.txt       — one date per line (YYYY-MM-DD)
        instruments/all.txt     — SYMBOL\tstart_date\tend_date
        features/SYMBOL/
            open.day.bin        — float32 array, one value per calendar day
            high.day.bin
            low.day.bin
            close.day.bin
            volume.day.bin
            factor.day.bin
"""

import struct
from pathlib import Path

import numpy as np
import pandas as pd

FEATURES = ["open", "high", "low", "close", "volume", "factor"]


class QlibWriter:
    def __init__(self, provider_dir: str | Path):
        self.provider_dir = Path(provider_dir)
        self._cal_dir = self.provider_dir / "calendars"
        self._inst_dir = self.provider_dir / "instruments"
        self._feat_dir = self.provider_dir / "features"

    def existing_calendar(self) -> list[pd.Timestamp]:
        cal_file = self._cal_dir / "day.txt"
        if not cal_file.exists():
            return []
        dates = []
        for line in cal_file.read_text().strip().splitlines():
            line = line.strip()
            if line:
                dates.append(pd.Timestamp(line))
        return sorted(dates)

    def existing_instruments(self) -> set[str]:
        inst_file = self._inst_dir / "all.txt"
        if not inst_file.exists():
            return set()
        symbols = set()
        for line in inst_file.read_text().strip().splitlines():
            parts = line.strip().split("\t")
            if parts:
                symbols.add(parts[0])
        return symbols

    def write(self, df: pd.DataFrame):
        """
        Merge new data with existing provider data and write everything.
        Handles calendar expansion and new instruments automatically.
        """
        if df.empty:
            return

        existing_cal = self.existing_calendar()
        existing_data = self._read_existing_features(existing_cal)

        merged = pd.concat([existing_data, df], ignore_index=True)
        merged = merged.drop_duplicates(subset=["instrument", "datetime"], keep="last")
        merged = merged.sort_values(["instrument", "datetime"])

        calendar = sorted(merged["datetime"].unique())
        self._write_calendar(calendar)
        self._write_instruments(merged)
        self._write_features(merged, calendar)

    def _read_existing_features(self, calendar: list[pd.Timestamp]) -> pd.DataFrame:
        if not calendar or not self._feat_dir.exists():
            return pd.DataFrame()

        cal_index = {i: d for i, d in enumerate(calendar)}
        rows: list[dict] = []

        for sym_dir in self._feat_dir.iterdir():
            if not sym_dir.is_dir():
                continue
            sym = sym_dir.name

            feat_data: dict[str, np.ndarray] = {}
            for feat in FEATURES:
                bin_path = sym_dir / f"{feat}.day.bin"
                if not bin_path.exists():
                    continue
                arr = self._read_bin(bin_path, len(calendar))
                if arr is not None:
                    feat_data[feat] = arr

            if not feat_data:
                continue

            for i, dt in cal_index.items():
                row = {"instrument": sym, "datetime": dt}
                has_data = False
                for feat in FEATURES:
                    arr = feat_data.get(feat)
                    if arr is not None and i < len(arr) and not np.isnan(arr[i]):
                        row[feat] = float(arr[i])
                        has_data = True
                    else:
                        row[feat] = np.nan
                if has_data:
                    rows.append(row)

        return pd.DataFrame(rows)

    def _read_bin(self, path: Path, cal_len: int) -> np.ndarray | None:
        data = path.read_bytes()
        if len(data) < 8:
            return None
        start_idx, count = struct.unpack("<II", data[:8])
        values = np.frombuffer(data[8:], dtype=np.float32)
        arr = np.full(cal_len, np.nan, dtype=np.float32)
        end = min(start_idx + len(values), cal_len)
        arr[start_idx:end] = values[: end - start_idx]
        return arr

    def _write_calendar(self, calendar: list):
        self._cal_dir.mkdir(parents=True, exist_ok=True)
        with open(self._cal_dir / "day.txt", "w") as f:
            for d in calendar:
                f.write(pd.Timestamp(d).strftime("%Y-%m-%d") + "\n")

    def _write_instruments(self, df: pd.DataFrame):
        self._inst_dir.mkdir(parents=True, exist_ok=True)
        lines = []
        for sym, grp in df.groupby("instrument"):
            start = grp["datetime"].min()
            end = grp["datetime"].max()
            lines.append(
                f"{sym}\t{pd.Timestamp(start).strftime('%Y-%m-%d')}\t{pd.Timestamp(end).strftime('%Y-%m-%d')}"
            )
        with open(self._inst_dir / "all.txt", "w") as f:
            f.write("\n".join(sorted(lines)) + "\n")

    def _write_features(self, df: pd.DataFrame, calendar: list):
        cal_index = {pd.Timestamp(d): i for i, d in enumerate(calendar)}
        cal_len = len(calendar)

        for sym, grp in df.groupby("instrument"):
            sym_dir = self._feat_dir / sym
            sym_dir.mkdir(parents=True, exist_ok=True)

            for feat in FEATURES:
                arr = np.full(cal_len, np.nan, dtype=np.float32)
                for _, row in grp.iterrows():
                    idx = cal_index.get(pd.Timestamp(row["datetime"]))
                    if idx is not None and not np.isnan(row.get(feat, np.nan)):
                        arr[idx] = float(row[feat])

                valid = np.where(~np.isnan(arr))[0]
                if len(valid) == 0:
                    continue

                start = int(valid[0])
                end = int(valid[-1]) + 1

                bin_path = sym_dir / f"{feat}.day.bin"
                with open(bin_path, "wb") as f:
                    f.write(struct.pack("<II", start, end - start))
                    f.write(arr[start:end].tobytes())

    def status(self) -> dict:
        cal = self.existing_calendar()
        instruments = self.existing_instruments()
        return {
            "provider_dir": str(self.provider_dir),
            "trading_days": len(cal),
            "date_range": (
                f"{cal[0].strftime('%Y-%m-%d')} to {cal[-1].strftime('%Y-%m-%d')}"
                if cal
                else "empty"
            ),
            "instruments": len(instruments),
            "symbols": sorted(instruments),
        }
