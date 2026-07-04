---
name: portfolio-accounting
description: Execute workstream 7 of IMPROVEMENT_PLAN.md — add real cost-basis tracking (weighted average cost on holdings), realized/unrealized P&L through the API and UI, a transaction-replay backfill, and decide fractional units for crypto. Use when asked about cost basis, gain/loss, or P&L accuracy.
---

# Portfolio accounting — cost basis & P&L

Read **workstream 7 in `IMPROVEMENT_PLAN.md`** first. The core problem: `Holding` has no cost column, so `Portfolio.tsx` falls back to current price and shows 0% gain/loss.

## Steps
1. **Schema**: `Holding.avg_cost` (`Numeric(15,4)`), `Transaction.realized_pnl` (`Numeric(15,2)`, nullable, sells only). Migration script in `backend/scripts/` (follow the pattern of `migrate_asset_classes.py`); fold into Alembic later if workstream 9 has landed.
2. **Transaction math** (`services.py process_transaction`): buy → `avg_cost = (old_qty*avg_cost + qty*price) / (old_qty + qty)`; sell → `avg_cost` unchanged, `realized_pnl = qty * (price − avg_cost)`; position closed → next buy starts a fresh basis. Use `Decimal` throughout, no float mixing.
3. **Backfill**: `backend/scripts/backfill_cost_basis.py` — replay all transactions per user in `date_transac` order, populate `avg_cost` and historical `realized_pnl`. Run on the dev DB (includes `simulate_year_transactions.py` data) and sanity-check totals.
4. **API**: `/holdings/{user_id}` adds `avg_cost`, `unrealized_pnl`, `unrealized_pnl_pct`; `/account/{user_id}` adds `total_unrealized_pnl`, `total_realized_pnl`; `/transactions` includes `realized_pnl`.
5. **Frontend**: delete the `h.purchase_price || h.cost_basis || h.average_cost` guessing chain in `Portfolio.tsx` (both fetch and refresh paths — extract one transform helper); gain/loss column in `HoldingsSection`; realized P&L on sell rows in `TransactionHistory`; total P&L stat in `BalanceSection`.
6. **Fractional units**: make an explicit call. If yes: `Holding.quantity`/`Transaction.quantity_transac` → `Numeric(20,8)`, allow fractions only for `asset_class='crypto'` (validate in `process_transaction`), update frontend quantity inputs/formatting. If deferring, record the decision in the plan.

## Verify
- Unit tests (`backend/flask_app/tests/`): buy 2@100 + 2@200 → avg 150; sell 1@250 → realized +100, avg still 150; sell-all + rebuy resets basis; sell-more-than-held still rejected.
- Backfill is idempotent (second run changes nothing).
- Portfolio page for the demo user shows correct non-zero gain/loss — verify in the browser preview.
