# InsightFolioV2 — Improvement Plan

## Phase 1 — ✅ complete

All five original workstreams shipped (details in CLAUDE.md "Current state"; skills kept in `.claude/skills/` as execution records):

| # | Workstream | Skill | Outcome |
|---|-----------|-------|---------|
| 1 | Stock data ingestion | `/improve-stock-ingestion` | Unified pipeline: provider failover, QC gate, dual SQLite+Qlib writes, state tracking, `manage` CLI |
| 2 | Funds, bonds, alternatives | `/expand-asset-classes` | `asset_class` on instruments, 57 seeded instruments across 6 classes, per-class scoring, Dashboard tabs |
| 3 | 5-year training window | `/extend-training-window` | Rolling 5y window, disjoint 80/10/10 splits, Score provenance, IC comparison in `backend/scripts/RESULTS.md` |
| 4 | Multi-model + ensemble | `/compare-prediction-models` | Model registry, per-model IC, ensemble scores, `/stockbyscore?model=` |
| 5 | Frontend fixes | `/frontend-polish` | Watchlist, real logout, protected routes, real day-change data, toasts, time filters |

Also shipped beyond the original plan: **`/recommendations`** — cross-class picks per (risk, horizon) profile via `PROFILE_MATRIX`, composite scoring (ML + volatility risk fit + horizon fit), and the Dashboard "Recommended Investments" section with risk/horizon pickers.

---

## Phase 2

| # | Workstream | Skill | Priority |
|---|-----------|-------|----------|
| 0 | Commit the existing work | — (one-time, see below) | **Do first** |
| 6 | Security hardening | `/security-hardening` | High — real holes |
| 7 | Portfolio accounting (cost basis / P&L) | `/portfolio-accounting` | High — correctness |
| 8 | ML ops (persistence, scheduled scoring, backtest) | `/ml-ops` | Medium |
| 9 | Infra: CI, migrations, Docker | `/infra-ci` | Medium — CI early pays off |
| 10 | Frontend phase 2 | `/frontend-phase2` | Medium |

Recommended order: 0 → 6 → 7, then 8 and 10 in parallel; 9's CI piece is worth doing right after 0 so everything else lands with tests running.

---

## 0. Commit the existing work (prerequisite, not a skill)

The repo has **one commit** ("initial commit") — all of Phase 1 sits uncommitted in the working tree, including untracked directories (`data_pipeline/`, `backend/tests/`, `.claude/`, new frontend pages). One bad `git checkout` loses months of work.

- Review `git status`, add a proper `.gitignore` pass (venv, `qlib_data/`, `app.db`, `node_modules` should already be ignored — verify).
- Commit Phase 1 (one commit or a few logical ones — ingestion / asset classes / scoring / frontend).
- From then on: feature branches per Phase 2 workstream.

---

## 6. Security hardening

### Verified holes (backend/flask_app/app/routes.py)
- **`POST /transactions` (line ~226) is unauthenticated** — creates a transaction for any user by email, arbitrary price, no balance check. Legacy duplicate of `/transactions/execute`.
- **`POST /users` (~194) and `POST /stocks` (~206)** — unauthenticated create endpoints, legacy.
- **Ops endpoints are public**: `POST /score` (kicks off ML training — free DoS), `/seed_database`, `/market-data/update`, `/market-data/{symbol}/populate`, `GET /yahoo/<symbol>` (open proxy to Yahoo). `/cron/daily` checks `X-CRON-SECRET` but `/market-data/update` does the same work with no check.
- `CORS(app)` is wide open; `JWT_SECRET_KEY` falls back to `"dev-secret-change-in-production"` (`app/__init__.py:20`).
- No rate limiting on `/login` / `/signup` / `/refresh`.

### Changes
1. **Delete legacy routes**: `POST /transactions`, `POST /users`, `POST /stocks` (grep frontend first — nothing should call them; `/transactions/execute` and `/signup` are the real paths). Remove or admin-gate `GET /yahoo/<symbol>`.
2. **Admin gate for ops endpoints**: reuse the `X-CRON-SECRET` pattern (or a dedicated `ADMIN_API_KEY` env var) as a decorator; apply to `/score`, `/market-data/update`, `/market-data/{symbol}/populate`. `/seed_database`: allow only when `app.debug` or the admin key is present.
3. **Config hardening** (`app/__init__.py`): CORS origins from env (default `http://localhost:3000`); refuse to start in non-debug mode with the default JWT secret.
4. **Rate limiting**: Flask-Limiter on `/login`, `/signup`, `/refresh` (e.g. 10/min/IP), in-memory storage is fine for this deployment.
5. **Stretch (separate decision)**: move JWTs from localStorage to httpOnly cookies — touches `apiClient.ts`, refresh flow, and needs CSRF protection; scope it before starting.

### Acceptance
- Every mutating endpoint requires JWT or the admin secret; tests assert 401/403 for each.
- App refuses to boot in production mode with the default secret; CORS rejects a foreign origin.

---

## 7. Portfolio accounting — cost basis & P&L

### Current state
- `Holding` has no cost column. `Portfolio.tsx` guesses (`h.purchase_price || h.cost_basis || h.average_cost || currentPrice`) — all undefined in the API response, so per-holding gain/loss silently falls back to 0%.
- No realized-P&L concept; crypto still whole-unit only.

### Changes
1. **Schema**: add `avg_cost` (`Numeric(15,4)`) to `Holding`. Add nullable `realized_pnl` (`Numeric(15,2)`) to `Transaction` (populated on sells). Alembic migration (workstream 9) or migration script in `backend/scripts/`.
2. **Transaction logic** (`services.py process_transaction`): on buy, update weighted average cost `(old_qty*avg + qty*price) / (old_qty+qty)`; on sell, keep `avg_cost` unchanged and record `realized_pnl = qty * (sell_price − avg_cost)`.
3. **Backfill**: `backend/scripts/backfill_cost_basis.py` — replay each user's transactions chronologically to populate `avg_cost` and historical `realized_pnl`. Run against dev DB and the simulated-year data.
4. **API**: `/holdings/{user_id}` returns `avg_cost`, `unrealized_pnl`, `unrealized_pnl_pct`; `/account/{user_id}` adds `total_unrealized_pnl` and `total_realized_pnl`; `/transactions` includes `realized_pnl` on sells.
5. **Frontend**: replace the guessing chain in `Portfolio.tsx` with `avg_cost` from the API; gain/loss column on holdings; realized P&L column (sells) in `TransactionHistory`; total P&L in `BalanceSection`.
6. **Fractional units (decide, then do or explicitly defer)**: crypto in whole coins is a poor UX at BTC prices. Switching means `Holding.quantity` / `Transaction.quantity_transac` → `Numeric(20,8)`, input validation per asset class (fractions for crypto only, or everywhere), and frontend number handling.

### Acceptance
- Buy 2 @ $100 then 2 @ $200 → avg_cost $150; sell 1 @ $250 → realized P&L $100, avg_cost still $150. Unit tests in `flask_app/tests/` for the math including edge cases (sell-all then rebuy resets basis).
- Portfolio page shows non-zero, correct gain/loss for the demo user.

---

## 8. ML ops — model persistence, scheduled scoring, backtest

### Current state
- `POST /score` retrains every model from scratch on every call (minutes of CPU); nothing persists models.
- `/cron/daily` refreshes market data but never re-scores — scores go stale silently.
- The Qlib backtest from workstream 4 (marked optional) was never done: we have IC numbers (`backend/scripts/RESULTS.md`) but no evidence the ensemble makes money as a portfolio.
- Crypto bars include weekends; equities don't — worth verifying how the shared Qlib calendar treats the mismatch in per-class runs.

### Changes
1. **Model persistence**: after training, pickle each fitted model to `qlib_data/models/{asset_class}/{model_name}.pkl` with a metadata JSON (train window, validation IC, feature config, created_at). `/score` accepts `{"retrain": false}` → load persisted models and predict-only (seconds instead of minutes). Refuse predict-only if the persisted train window is older than a configurable staleness threshold.
2. **Scheduled scoring**: extend `/cron/daily` — after the data update, run predict-only scoring daily and a full retrain weekly (e.g. Saturday, keyed off weekday, or a separate `/cron/weekly` route). Log outcomes to the `Log` table or app logger.
3. **Staleness surfacing**: `/stockbyscore` and `/recommendations` include `scored_at`; frontend can badge stale scores (>3 trading days).
4. **Backtest**: `backend/scripts/backtest_ensemble.py` — Qlib `TopkDropoutStrategy` + `backtest` on the test segment, per asset class and for the ensemble vs. each single model; annualized return, Sharpe, max drawdown appended to `RESULTS.md`.
5. **Calendar check**: inspect `qlib_data/calendars/` handling for crypto weekend bars; if the union calendar creates NaN-heavy equity rows, either trim crypto to the equity calendar for scoring or document that per-class runs isolate the issue.

### Acceptance
- `POST /score {"retrain": false}` returns in seconds using persisted models; daily cron keeps `created_at` fresh without manual calls.
- `RESULTS.md` gains a backtest table comparing ensemble vs. single models.

---

## 9. Infra — CI, migrations, Docker

### Changes
1. **CI (GitHub Actions)**: on push/PR — backend job (Python 3.12, `pip install -r requirements.txt`, run both suites: `backend/tests/` and `backend/flask_app/tests/`), frontend job (`npm ci`, `npm test -- --watchAll=false`, `npm run build`). Cache pip/npm. Note: pyqlib install is heavy — if CI time hurts, split pipeline tests (no qlib import) from scoring tests and mark the latter `slow`.
2. **Alembic**: init against current models, generate a baseline revision, port the one-off scripts' logic (`migrate_asset_classes.py`, `migrate_score_provenance.py`) into revisions, document `alembic upgrade head` in CLAUDE.md as the standard flow. Keep `db.create_all()` only for brand-new dev DBs.
3. **Docker**: backend Dockerfile (3.12-slim + libomp for LightGBM), frontend Dockerfile (build + nginx serve), `docker-compose.yml` with volumes for `app.db` and `qlib_data/`, env file for secrets. One command: `docker compose up`.
4. **Optional**: pre-commit hooks (ruff + eslint) — cheap once CI exists.

### Acceptance
- A PR shows green checks for both backend suites and the frontend build.
- Fresh clone → `docker compose up` → working app with seeded data.

---

## 10. Frontend phase 2

### Changes
1. **Allocation view** (Portfolio): donut/bar breakdown of holdings by `asset_class` and by sector (data already in holdings payloads once joined to instrument fields); alongside `BalanceSection`.
2. **Gain/loss display**: depends on workstream 7 — per-holding unrealized P&L column, total P&L stat, realized P&L in transaction history.
3. **Settings page**: change password (needs a `PUT /users/me/password` endpoint verifying the old password); risk profile setting — repurpose `User.risk_averse` into a 3-level `risk_profile` (conservative/balanced/aggressive) that **defaults the Recommended Investments picker** so recommendations are personalized on load.
4. **Deep-linkable stock pages**: `/stocks/:symbol` route rendering the detail view (chart, stats, buy/sell, watchlist star) as a page; modal stays for quick view; cards get a "open" affordance. Enables sharing/bookmarking.
5. **Mobile responsiveness**: audit at 375px — TopNav (hamburger or collapse), stock grids (1-col), Portfolio chart and tables (horizontal scroll or stacked cards), modals (full-screen on small viewports).
6. **E2E tests**: Playwright — one spec covering signup → search → buy → portfolio shows holding → sell → watchlist add/remove → logout, run against local backend+frontend; add to CI (workstream 9) as a separate job.

### Acceptance
- Allocation chart matches holdings math; recommendations default to the saved risk profile.
- The full user journey passes as a Playwright spec, and the app is usable at 375px without horizontal scroll.

---

## Cross-cutting notes
- **Python 3.12 venv** (`backend/venv`) for anything touching pyqlib.
- Schema changes in 7 go through Alembic once 9 lands — if 7 ships first, use a `backend/scripts/` migration and fold it into the Alembic baseline later.
- Frontend gain/loss (10.2) blocks on 7; everything else in 10 is independent.
