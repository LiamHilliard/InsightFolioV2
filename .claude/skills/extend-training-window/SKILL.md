---
name: extend-training-window
description: Execute workstream 3 of IMPROVEMENT_PLAN.md — fetch 5+ years of history and make the Qlib scoring window dynamic (rolling 5-year train/valid/test splits ending today) instead of hardcoded 2024 dates. Use when asked to give the model more training data or a longer window.
---

# Extend training window to 5+ years

Read **workstream 3 in `IMPROVEMENT_PLAN.md`** first. All scoring runs need the Python 3.12 venv (`backend/venv` — pyqlib doesn't support 3.13+).

## Context
- `backend/flask_app/app/scoring.py` hardcodes `start_date=2024-01-01`, `end_date=2024-12-31`, `train_end_date=2024-10-31` in `load_config_from_env`, and its `valid`/`test` segments are **identical** (`build_dataset`) — fix both.
- The pipeline already supports long fetches: `python -m data_pipeline fetch --from-app --years 5`.

## Steps
1. **Fetch data**: run the 5-year fetch from `backend/` in the venv. Verify per-symbol row counts in `qlib_data/` (and SQLite, if `/improve-stock-ingestion` has run); log symbols with shorter history (recent IPOs) but don't exclude them.
2. **Dynamic window** in `load_config_from_env`: default `end_date = today`, `start_date = today − 5 years`; keep env/override support (`QLIB_START_DATE` etc.).
3. **Proportional, disjoint splits**: replace the single `train_end_date` with train 80% / valid 10% / test 10% of available dates; update `build_dataset` segments so valid and test do not overlap.
4. **Score provenance**: add `model_name`, `train_start`, `train_end`, `created_at` to the `Score` model and write them wherever `/score` persists results (`routes.py`). Handle the schema change (migration script or delete-DB-and-reseed for dev).
5. **Evaluate**: script in `backend/scripts/` comparing validation IC / Rank IC for the 5-year window vs. the old 1-year config; record results in the plan file or a RESULTS.md.

## Verify
- `POST /score` with no params trains on ≥5 years ending today; `Score` rows carry window metadata.
- The comparison script runs clean and its numbers are documented.
