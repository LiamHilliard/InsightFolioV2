---
name: expand-asset-classes
description: Execute workstream 2 of IMPROVEMENT_PLAN.md — expand the app beyond equities to funds (ETFs), bonds (bond ETFs), and alternatives (REITs, commodities, crypto) across schema, seed data, API, scoring, and UI. Use when asked to add funds, bonds, or alternative investments.
---

# Expand to funds, bonds, and alternative investments

Read **workstream 2 in `IMPROVEMENT_PLAN.md`** first. Prefer running this after `/improve-stock-ingestion` so new instruments flow through one pipeline.

## Instrument choices (retail data availability)
- Funds: SPY, QQQ, VTI, VOO, sector SPDRs.
- Bonds: bond ETFs as proxies — TLT, IEF, SHY, AGG, BND, LQD, HYG, TIP (individual bond quotes aren't available from these providers).
- Alternatives: REITs (VNQ, O, PLD), commodities (GLD, SLV, USO, DBC), crypto (BTC-USD, ETH-USD).

## Steps
1. **Schema** (`backend/flask_app/app/models.py`): add to `Stock` — `asset_class` (values matching the pipeline `AssetClass` enum in `data_pipeline/providers/base.py`), nullable `expense_ratio`, `yield_pct`, `duration`, `category`. `db.create_all()` won't alter existing tables: write a small migration script or document delete-DB-and-reseed for dev. Decide fractional-unit handling for crypto (v1: whole units is fine; note it).
2. **Seed data**: extend `backend/flask_app/data/stocks.json` with the instruments above (asset_class on every record, including existing equities); update `seed.py` for the new fields; backfill history via `python -m data_pipeline fetch --symbols ... --asset-class ...`.
3. **API** (`routes.py`, `services.py`): `asset_class` filter on `/search`; `?asset_class=` on `/popular` and `/stockbyscore`; include `asset_class` in stock payloads. Transactions/holdings are instrument-id based — verify, don't rewrite.
4. **Scoring**: score per asset class (separate workflow runs per class) so cross-sectional Alpha158 features don't mix bonds with equities; `/stockbyscore` ranks within a class.
5. **Frontend**: asset-class tabs (All/Stocks/Funds/Bonds/Alternatives) on Dashboard sections and search filters; class badge + class-specific stat on `StockCard`; pass `asset_class` through `transactionService.ts` types.

## Verify
- Search → filter Bonds → buy AGG → appears in holdings with a real chart.
- `/stockbyscore?asset_class=etf` returns fund-only rankings.
- Use the browser preview to verify tabs, badges, and the buy flow end-to-end.
