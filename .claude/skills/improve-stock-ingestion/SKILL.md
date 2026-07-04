---
name: improve-stock-ingestion
description: Execute workstream 1 of IMPROVEMENT_PLAN.md — unify stock data ingestion into the data_pipeline, add provider failover, data-quality checks, fetch tracking, scheduled refresh, and DB-driven symbol management. Use when asked to improve how stock/market data comes into the app.
---

# Improve stock data ingestion

Read **workstream 1 in `IMPROVEMENT_PLAN.md`** first — it is the source of truth for scope and acceptance criteria. This skill is the execution guide.

## Context
- Pipeline: `backend/data_pipeline/` (cli.py, config.py, qlib_writer.py, providers/). Writes only Qlib binaries today.
- App-side data: `MarketData` model in `backend/flask_app/app/models.py`, seeded from JSON via `seed.py`, or per-symbol via `POST /market-data/{symbol}/populate` in `routes.py` (its own Yahoo code — this duplication is the core problem).
- Run everything in the existing venv (`backend/venv`, Python 3.12).

## Steps
1. **SQLite writer**: create `backend/data_pipeline/sqlite_writer.py` that upserts pipeline DataFrames into `market_data` (respect the `uq_instrument_datetime` constraint; batch inserts). Wire it into `fetch`/`update` in `cli.py` so one run writes both SQLite and Qlib formats. Import the Flask models via the app factory or use raw SQLAlchemy against the same DB file — keep the pipeline importable without starting Flask.
2. **Refactor `/market-data/{symbol}/populate`** to call the pipeline instead of its own Yahoo logic.
3. **Provider failover**: in the fetch path, on error/rate-limit fall through to the next configured provider that `supports()` the asset class (`providers/base.py`); add retry with exponential backoff. Log which provider served each symbol.
4. **QC gate**: before writing — dedupe (instrument, datetime), drop/flag NaN and zero-volume rows, check high ≥ low, detect calendar gaps; emit a per-symbol QC summary.
5. **Fetch state**: add an `ingestion_log` table (or state JSON) tracking per-symbol last fetch, provider, rows, warnings. `update` uses it for incremental ranges; `status` reports it.
6. **Refresh endpoint**: `POST /market-data/update` runs an incremental update for all DB instruments and refreshes `Stock.price` from latest close. Document a daily cron example in CLAUDE.md.
7. **Symbol management**: make `--from-app` read symbols from the DB; add a `manage` CLI subcommand to add/remove instruments (provider metadata lookup + history backfill).

## Verify
- `python -m data_pipeline update --from-app` refreshes both stores; running it twice is a fast no-op.
- Unset API keys / simulate provider failure → clean fallback and report, no traceback.
- Add pytest coverage for the QC gate and sqlite writer under `backend/tests/`.
