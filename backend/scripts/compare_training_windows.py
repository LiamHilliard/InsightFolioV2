"""Compare validation IC / Rank IC: 5-year dynamic window vs. the old 1-year config.

Trains the same LGBModel + Alpha158 setup twice:
  1. "old-1y":  the previously hardcoded window (2024-01-01 .. 2024-12-31,
     train end 2024-10-31). Evaluated on its valid segment 2024-11 .. 2024-12
     (which the old code also reused as test).
  2. "new-5y":  the dynamic rolling window (today - 5y .. today) with
     disjoint 80/10/10 train/valid/test splits.

For each run it reports mean IC (per-day Pearson corr of prediction vs. label),
ICIR (mean/std), and mean Rank IC (Spearman) on the *validation* segment,
and writes the table to scripts/RESULTS.md.

Usage (from backend/, in the py3.12 venv):
    cd flask_app && ../venv/bin/python ../scripts/compare_training_windows.py
"""

import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "flask_app"))

from app.scoring import (  # noqa: E402
    QlibConfig,
    build_dataset,
    compute_segments,
    ensure_qlib_initialized,
    load_config_from_env,
    train_model,
    _resolve_symbols,
)

from qlib.data.dataset.handler import DataHandlerLP  # noqa: E402

RESULTS_PATH = Path(__file__).resolve().parent / "RESULTS.md"


def evaluate_window(name: str, config: QlibConfig) -> dict:
    symbols = _resolve_symbols(config)
    segments = compute_segments(config)
    dataset = build_dataset(config, symbols, segments)
    model = train_model(dataset)

    pred = model.predict(dataset, segment="valid")
    if isinstance(pred, pd.DataFrame):
        pred = pred.iloc[:, 0]
    label = dataset.prepare("valid", col_set="label", data_key=DataHandlerLP.DK_L)
    df = pd.DataFrame({"score": pred, "label": label.iloc[:, 0]}).dropna()

    by_day = df.groupby(level="datetime")
    ic = by_day.apply(lambda d: d["score"].corr(d["label"]))
    rank_ic = by_day.apply(lambda d: d["score"].corr(d["label"], method="spearman"))

    result = {
        "name": name,
        "train": segments["train"],
        "valid": segments["valid"],
        "test": segments["test"],
        "valid_days": int(ic.count()),
        "ic_mean": float(ic.mean()),
        "icir": float(ic.mean() / ic.std()) if ic.std() else float("nan"),
        "rank_ic_mean": float(rank_ic.mean()),
    }
    print(
        f"[{name}] train {result['train'][0]}..{result['train'][1]}  "
        f"valid {result['valid'][0]}..{result['valid'][1]}  "
        f"IC={result['ic_mean']:.4f}  ICIR={result['icir']:.4f}  "
        f"RankIC={result['rank_ic_mean']:.4f}  ({result['valid_days']} valid days)"
    )
    return result


def main() -> None:
    new_config = load_config_from_env()
    ensure_qlib_initialized(new_config)

    old_config = QlibConfig(
        provider_uri=new_config.provider_uri,
        region=new_config.region,
        symbols=new_config.symbols,
        start_date="2024-01-01",
        end_date="2024-12-31",
        train_end_date="2024-10-31",
        valid_end_date="2024-11-30",  # old code had valid==test; carve a valid month
    )

    results = [
        evaluate_window("old-1y (hardcoded 2024)", old_config),
        evaluate_window("new-5y (dynamic)", new_config),
    ]

    lines = [
        "# Training-window comparison (workstream 3)",
        "",
        f"Generated {date.today().isoformat()} by `scripts/compare_training_windows.py`.",
        "Model: LGBModel on Alpha158, 30 app instruments. Metrics on the validation segment.",
        "",
        "| Window | Train | Valid | Valid days | IC (mean) | ICIR | Rank IC (mean) |",
        "|--------|-------|-------|-----------:|----------:|-----:|---------------:|",
    ]
    for r in results:
        lines.append(
            f"| {r['name']} | {r['train'][0]} .. {r['train'][1]} | "
            f"{r['valid'][0]} .. {r['valid'][1]} | {r['valid_days']} | "
            f"{r['ic_mean']:.4f} | {r['icir']:.4f} | {r['rank_ic_mean']:.4f} |"
        )
    lines += [
        "",
        "Notes:",
        "- The old config trained on ~10 months of 2024 and reused its valid segment as test;",
        "  here it is evaluated on a carved-out 2024-11 valid month for a fair comparison.",
        "- The new config uses a rolling 5-year window ending today with disjoint 80/10/10 splits.",
        "",
    ]
    RESULTS_PATH.write_text("\n".join(lines))
    print(f"\nWrote {RESULTS_PATH}")


if __name__ == "__main__":
    main()
