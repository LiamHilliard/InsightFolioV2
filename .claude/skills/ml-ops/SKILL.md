---
name: ml-ops
description: Execute workstream 8 of IMPROVEMENT_PLAN.md — persist trained Qlib models for a fast predict-only /score path, wire daily scoring + weekly retrain into the cron job, run the TopkDropoutStrategy backtest, and check crypto calendar handling. Use when asked about model persistence, scheduled scoring, score staleness, or backtesting.
---

# ML ops — persistence, scheduled scoring, backtest

Read **workstream 8 in `IMPROVEMENT_PLAN.md`** first. Everything runs in the Python 3.12 venv (`backend/venv`). Relevant files: `backend/flask_app/app/scoring.py`, `ensemble.py`, the `/score` and `/cron/daily` routes, `backend/scripts/RESULTS.md`.

## Steps
1. **Model persistence**: after training, pickle each fitted model to `qlib_data/models/{asset_class}/{model_name}.pkl` + a sidecar metadata JSON (train window, validation IC, created_at, symbols hash). `/score` accepts `{"retrain": false}`: load persisted models, rebuild only the inference dataset, predict, re-ensemble, save Scores. Refuse (clear error) if persisted models are missing or older than a staleness threshold (env-configurable, default ~10 days).
2. **Scheduled scoring**: extend the `/cron/daily` handler — after the market-data update, run predict-only scoring; on a configured weekday (default Saturday) run a full retrain instead. Log outcome (per-class success/failure, duration) via the app logger and/or `Log` table. Update the crontab examples in CLAUDE.md.
3. **Staleness surfacing**: include `scored_at` (Score.created_at) in `/stockbyscore` and `/recommendations` payloads; frontend badge for scores older than 3 trading days (small change — coordinate with `/frontend-phase2` if it's in flight).
4. **Backtest**: `backend/scripts/backtest_ensemble.py` — Qlib `TopkDropoutStrategy` + `backtest_daily` on the **test segment only**, per asset class: each single model vs. the ensemble. Report annualized return, information ratio/Sharpe, max drawdown; append a table to `backend/scripts/RESULTS.md`. Equity class is the meaningful one (30 instruments); note small-universe caveats for the others.
5. **Calendar check**: crypto trades weekends, equities don't. Inspect the generated `qlib_data/calendars/day.txt` — if crypto weekend bars are inflating the calendar and creating NaN-heavy rows for equities, trim crypto to the shared calendar at ingestion or scoring time, and document the decision.

## Verify
- `POST /score {"retrain": false}` completes in seconds and updates Score rows; `{"retrain": true}` (or default) still does the full run.
- Simulated cron call (`X-CRON-SECRET` header) runs update + scoring end-to-end.
- `RESULTS.md` contains the backtest comparison table; pytest coverage for the persistence load/save round-trip with a stubbed model.
