# InsightFolioV2

Stock portfolio management app — users sign up, get virtual cash, browse/search stocks, buy/sell, and track portfolio performance.

## Roadmap

See [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md) for the current improvement plan (data ingestion, asset-class expansion, 5-year training window, multi-model scoring, frontend polish). Each workstream has a matching skill in `.claude/skills/` — invoke it to execute that workstream.

## Architecture

- **Backend**: Flask + SQLAlchemy + SQLite + JWT auth (`backend/flask_app/`)
- **Frontend**: React 19 + TypeScript (CRA) (`frontend/`)
- **Seed data**: JSON files in `backend/flask_app/data/` (stocks, market data, users)

## Running locally

```bash
# Backend (port 5001) — first time setup
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Start backend
cd flask_app
python run.py                    # creates SQLite DB + schema automatically
# In another terminal:
curl -X POST http://127.0.0.1:5001/seed_database   # loads 30 stocks, 900 market data records, demo user

# Frontend (port 3000)
cd frontend
npm install
npm start
```

After initial setup, subsequent runs just need:
```bash
cd backend/flask_app && source ../venv/bin/activate && python run.py
```

Demo user: `demo@insightfolio.com` / `DemoPass123!`

## Project structure

```
backend/
  flask_app/
    app/
      __init__.py       # create_app factory, SQLite config, auto db.create_all()
      models.py         # User, Stock, Score, Log, Transaction, Account, Holding, MarketData
      routes.py         # ~28 endpoints (auth, stocks, transactions, holdings, accounts, portfolio)
      services.py       # Business logic (process_transaction, search_stocks, calculate_portfolio_history)
      seed.py           # Loads JSON seed data, idempotent
      extensions.py     # db, bcrypt, jwt instances
      scoring.py        # Qlib ML scoring (Alpha158 + LightGBM)
    data/
      stocks.json       # 30 US stocks with metadata
      market_data.json  # ~900 OHLCV records (30 stocks × 30 days from Yahoo Finance)
      users.json        # Demo user
    run.py              # Entry point
  data_pipeline/        # Standalone data ingestion pipeline (the ONLY ingestion path)
    cli.py              # CLI: fetch, update, status, manage
    pipeline.py         # Orchestration: fetch -> QC -> SQLite + Qlib writes -> state
    fetcher.py          # Provider failover + retry with exponential backoff
    qc.py               # Data-quality gate (dedupe, NaN, high>=low, gaps)
    state.py            # Per-symbol ingestion state (qlib_data/ingestion_state.json)
    config.py           # Provider chain config
    qlib_writer.py      # Incremental Qlib binary format writer
    sqlite_writer.py    # Upserts into the app's market_data table (no Flask import)
    providers/
      base.py           # Abstract provider + AssetClass enum
      yahoo.py          # Yahoo Finance (free)
      alpha_vantage.py  # Alpha Vantage (API key)
      polygon.py        # Polygon.io (API key)
      tiingo.py         # Tiingo (API key)
  simulate_year_transactions.py   # Generates realistic transaction history for testing

frontend/
  src/
    pages/              # Landing, Login, SignUp, Dashboard, Portfolio
    components/         # StockCard, SearchBar, HoldingDetailModal, BalanceSection, etc.
    services/
      apiClient.ts      # Axios instance with JWT interceptor, base URL from REACT_APP_API_URL
      transactionService.ts  # API wrappers (processTransaction, getUserHoldings, etc.)
    contexts/
      AuthContext.tsx    # Auth state (user, token in localStorage)
```

## Key API endpoints

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| POST | /signup | - | Create user + $10k account |
| POST | /login | - | Returns JWT access + refresh tokens |
| POST | /refresh | JWT (refresh) | Exchange refresh token for new access token |
| POST | /search | - | Full-text instrument search with filters (incl. `asset_class`) |
| GET | /popular | - | Top instruments by transaction turnover (`?asset_class=` filter) |
| GET | /stockbyscore | - | Top instruments ranked by ML score within a class (`?asset_class=`, `?model=`; `ml_score` in payload) |
| GET | /recommendations | - | Top cross-class picks for a risk profile + time horizon (`?risk=conservative`/`balanced`/`aggressive`, `?horizon=short`/`medium`/`long`, `?limit=`); class mix from `PROFILE_MATRIX` in services.py, ranked within each class by an equal-weight composite of ML return score, volatility-based risk fit, and horizon fit (`composite_score` in payload) |
| POST | /transactions/execute | JWT | Buy/sell with balance validation |
| GET | /transactions | JWT | User's full transaction history |
| GET | /holdings/{user_id} | JWT | User's current positions with prices |
| GET | /account/{user_id} | JWT | Returns `cash_balance` + `holdings_value` |
| GET | /portfolio/history/{user_id} | JWT | Daily portfolio value history |
| GET | /watchlist | JWT | User's watched stocks with day change |
| POST | /watchlist | JWT | Add stock (`{"stock_id"}` or `{"symbol"}`) |
| DELETE | /watchlist/{stock_id} | JWT | Remove stock from watchlist |
| GET | /market-data/{symbol}/history | - | Historical close prices for a stock |
| POST | /market-data/{symbol}/populate | - | Incremental pipeline update for one symbol (1y backfill if new) |
| POST | /market-data/update | - | Incremental pipeline update for all DB instruments + Stock.price refresh |
| POST | /cron/daily | X-CRON-SECRET header | Daily job — runs the same market-data update |
| POST | /seed_database | - | Load JSON seed data |

## Current state (as of workstream 2 completion)

### What works
- Full auth flow (signup → login → JWT) with refresh tokens (15min access / 30-day refresh)
- Silent token refresh on 401 with request queuing (no hard redirect unless refresh fails)
- AuthContext.login() handles real API call; LoginForm and SignUpForm use it
- Stock browsing (popular, search with multi-filter, by score)
- Buy/sell transactions with balance/holdings validation
- Portfolio page (holdings, account balance, history chart, transaction history)
- Transaction history table on Portfolio page (date, type, symbol, qty, price, total)
- Holding detail modal shows real historical price chart from MarketData (30 days)
- Market data from Yahoo Finance (endpoint exists, seed data bundled)
- Frontend wired to real API (no more hardcoded data)
- **Qlib ML scoring** — Alpha158 features + LightGBM model, trained on a rolling 5-year window ending today (workstream 3): dynamic dates with disjoint 80/10/10 train/valid/test splits, overridable via `QLIB_START_DATE`/`QLIB_END_DATE`/`QLIB_TRAIN_END_DATE`/`QLIB_VALID_END_DATE`
- **Score provenance** — `Score` rows carry `model_name`, `train_start`, `train_end`, `created_at`; migration script `backend/scripts/migrate_score_provenance.py`; window IC comparison in `backend/scripts/RESULTS.md`
- **`/score` endpoint** — runs scoring workflow, saves latest predictions to Score table
- **`/stockbyscore` endpoint** — returns stocks ranked by ML prediction score (with fallback when no scores exist)
- **Recommended investments** — `/recommendations` allocates 10 slots across asset classes per (risk, horizon) profile via `PROFILE_MATRIX` in services.py (9 cells: conservative/balanced/aggressive × short/medium/long; conservative never holds crypto, short horizons lean fast movers, long horizons lean diversified compounders). Within each class instruments are ranked by an equal-weight composite in [0,1]: ML return score (percentile rank of the latest ensemble prediction, 0.5 when unscored), risk fit (realized 90-day annualized volatility from MarketData min-max normalized, static per-class fallback for thin history, matched to the risk tolerance via `_risk_fit`), and horizon fit (`HORIZON_FIT` per class; bonds also compare duration to `BOND_TARGET_DURATION`). Responses always carry `composite_score`; `ml_score` only when scored. Dashboard's "Recommended Investments" section has a Conservative/Balanced/Aggressive picker plus a Short/Medium/Long time-horizon picker; it spans all classes and ignores the asset tabs.
- **Watchlist** (workstream 5) — `watchlist` table, GET/POST/DELETE endpoints, Watchlist page, star toggles on stock cards and the detail modal
- **Real day change** — `/popular`, `/search`, `/stockbyscore`, `/watchlist` compute `change`/`change_pct` from the last two MarketData closes (no more fabricated values)
- **Protected routes** — `<ProtectedRoute>` wrapper (react-router `Navigate`); TopNav Logout clears auth state
- **Trade feedback** — toast notifications (ToastContext, `aria-live`) on buy/sell/watchlist actions; Portfolio and Dashboard refresh after trades
- **Portfolio time filter** — 3D/1W/1M/YTD filter portfolio history by real ISO dates (`PerformancePoint.date`)
- **Transaction history** — type filter (All/Buys/Sells) + "Show more" pagination
- **Multi-asset-class support** (workstream 2) — the `stocks` table is now the instrument table: `asset_class` (matches the pipeline `AssetClass` enum: `equity`/`etf`/`bond`/`reit`/`commodity`/`crypto`) plus nullable `expense_ratio`, `yield_pct`, `duration`, `category`. 57 seeded instruments (30 equities, 10 ETFs, 8 bond ETFs, 3 REITs, 4 commodity ETFs, 2 crypto); bonds/commodities are ETF proxies (individual bond quotes aren't retail-available). `/search`, `/popular`, `/stockbyscore` filter by class (comma-separated values allowed). Frontend: All/Stocks/Funds/Bonds/Alternatives tabs on the Dashboard (Alternatives = `reit,commodity,crypto`), class badges + class-specific stats on cards (helpers in `frontend/src/utils/assetClasses.ts`). Existing dev DBs: run `backend/scripts/migrate_asset_classes.py`, then `POST /seed_database` to insert the new instruments (or delete `app.db` and reseed). Holdings/transactions stay whole-unit (`BigInteger`) — crypto trades in whole coins in v1.

### Qlib scoring setup
- Requires **Python 3.12** (pyqlib doesn't support 3.13+)
- **Data pipeline** (`backend/data_pipeline/`) fetches OHLCV data and writes Qlib's binary provider format
- Call `POST /score` to run the ML scoring workflow and populate the Score table
- **Scoring runs per asset class** (workstream 2): `/score` groups DB instruments by `asset_class` and runs one workflow per class — Alpha158 features are cross-sectionally normalized, so bonds must never be ranked against equities. Response shape: `{"asset_classes": {<class>: {segments, models, ensemble}}, "errors": {}, "saved_to_db": N}`. Passing explicit `{"config": {"symbols": [...]}}` skips the split and scores that universe in one run.
- `qlib_data/` directory is generated (gitignored) — contains binary provider files for Qlib

### Data pipeline usage

The pipeline is the **single ingestion path**: every `fetch`/`update` run applies a QC gate
(dedupe, NaN/corrupt-bar drops, zero-volume flags, calendar-gap detection), writes **both**
the app's SQLite `market_data` table and the Qlib binary provider, records per-symbol state
in `qlib_data/ingestion_state.json`, and refreshes `Stock.price` from the latest close (on
`update`). Provider failures fall through the provider chain with retry + exponential backoff.
The Flask endpoints `/market-data/{symbol}/populate`, `/market-data/update`, and `/cron/daily`
all call into this pipeline.

```bash
cd backend && source venv/bin/activate

# Fetch 5 years of data for all app instruments (reads the DB stocks table;
# each symbol is fetched under its own asset_class from the DB)
python -m data_pipeline fetch --from-app --years 5

# Fetch specific symbols (single class per run via --asset-class, default equity)
python -m data_pipeline fetch --symbols AAPL,MSFT,GOOGL --years 5

# Incremental update (only new days since last run; fast no-op when current)
python -m data_pipeline update --from-app

# Show ingestion state (last date / provider / rows / QC warnings per symbol)
python -m data_pipeline status

# Add an instrument: Yahoo metadata lookup + stocks row + 5y history backfill
# (--asset-class sets the class and pulls fund metadata: expense ratio, yield, category)
python -m data_pipeline manage add NVDA
python -m data_pipeline manage add TLH --asset-class bond
# Remove an instrument (drops its market_data too; --keep-data to retain)
python -m data_pipeline manage remove NVDA
python -m data_pipeline manage list

# Use a specific provider (requires API key in env)
python -m data_pipeline fetch --symbols BTC-USD --asset-class crypto --provider tiingo
```

Pipeline tests live in `backend/tests/` (`venv/bin/python -m pytest tests/`); app tests in `backend/flask_app/tests/` (`venv/bin/python -m pytest flask_app/tests/`).

**Daily refresh (after US market close)** — either hit the endpoint or run the CLI. Example crontab entry (10:30pm UTC ≈ 5:30pm ET, Mon–Fri):
```cron
30 22 * * 1-5 curl -s -X POST http://127.0.0.1:5001/market-data/update
# or, without the server running:
30 22 * * 1-5 cd /path/to/backend && venv/bin/python -m data_pipeline update --from-app
```

Supported providers (set API key env vars for paid ones):
- **Yahoo Finance** — free, equities/ETFs/crypto (default)
- **Tiingo** — `TIINGO_API_KEY`, equities/ETFs/crypto
- **Alpha Vantage** — `ALPHA_VANTAGE_API_KEY`, equities/ETFs/forex/crypto
- **Polygon.io** — `POLYGON_API_KEY`, full market (equities/ETFs/bonds/forex/crypto/commodities)

## Conventions
- Backend uses SQLAlchemy 2.0 style (`db.session.get()`, `select()`) 
- Column names in models use PascalCase SQL names mapped to snake_case Python attrs
- JWT identity is the user_id as a string
- Access tokens expire in 15 minutes; refresh tokens in 30 days
- Frontend uses `apiClient` (from `services/apiClient.ts`) for all API calls — includes JWT token automatically, silently refreshes on 401
