---
name: frontend-polish
description: Execute workstream 5 of IMPROVEMENT_PLAN.md — fix every dead/broken frontend button (Watchlist, Logout, fake fallback data, half-implemented time filters) and add UX improvements (toasts, loading/empty states, protected routes, search UX). Use when asked to make frontend pages and buttons work or improve the UI.
---

# Frontend fixes + improvements

Read **workstream 5 in `IMPROVEMENT_PLAN.md`** first — it lists the known bugs with file/line references. Fix bugs before adding improvements. Verify visually with the browser preview tools against the running backend (backend on :5001, frontend on :3000; demo user `demo@insightfolio.com` / `DemoPass123!`).

## Bug list (fix in this order)
1. **Logout** (`frontend/src/components/layout/TopNav.tsx`): call `logout()` from `useAuth()` (clear token/localStorage) before navigating to `/`.
2. **Watchlist** (`TopNav.tsx`): dead button. Build it — backend `watchlist` table + `GET/POST/DELETE /watchlist` endpoints (JWT), Watchlist page reusing `StockSection`, star toggle on `StockCard`/`HoldingDetailModal`, `/watchlist` route.
3. **apiClient consistency** (`frontend/src/pages/Dashboard/Dashboard.tsx`): replace raw `axios` calls (`/popular`, `/stockbyscore`, `/search`) with `apiClient` from `services/apiClient.ts`; delete the hand-rolled `API_BASE`.
4. **Fake data**: remove hardcoded change/changePercent fallbacks in Dashboard's popular stocks and the fabricated `fallbackPerformance` modal chart. Backend: return real day change (last two closes from `MarketData`) in `/popular`, `/search`, `/stockbyscore`. Frontend: use `getStockPriceHistory` for the Dashboard modal (Portfolio already does this correctly).
5. **Protected routes**: replace `window.location.href = '/login'` in Dashboard/Portfolio with a `<ProtectedRoute>` wrapper using react-router `<Navigate>`.
6. **Time filter** (`frontend/src/pages/Portfolio/Portfolio.tsx`): `filterHistoricalData` computes `cutoffDate` then ignores it and YTD returns everything — filter by real dates (carry ISO dates on `PerformancePoint`); remove or implement the no-op `holdingsWithFilteredGrowth`.
7. **Account field mapping** (`Portfolio.tsx` `fetchAccount`): `accountBalance = account.account_balance` / `holdingsValue = account.balance` looks swapped — check the `/account/{user_id}` response in `routes.py` and rename unambiguously.

## Improvements (after bugs)
- Trade feedback: success/error toasts on buy/sell; refresh Dashboard data after trades.
- Loading skeletons, empty states ("Search stocks to make your first trade"), and retry-on-error for every data section.
- Search UX: debounce, spinner, no-results state; move Dashboard's client-side filter/sort into backend `/search`.
- Show ML score/rank on "Top 10 by Score" cards and in the detail modal.
- Detail modal: range selector (1M/6M/1Y/5Y once 5-year data exists), day change/volume/sector, disable Sell at 0 shares.
- Transaction history: pagination, type/symbol filter, column sort.
- Extract the duplicated holdings-transform in `Portfolio.tsx` into one helper; pick one CSS convention for new work.
- Accessibility: modal focus trap, `aria-live` on trade results, keyboard nav on cards.

## Verify
Full manual pass in the browser preview: landing → signup → login → search → buy → portfolio → sell → watchlist → logout. Check console for errors at each step; screenshot the result.
