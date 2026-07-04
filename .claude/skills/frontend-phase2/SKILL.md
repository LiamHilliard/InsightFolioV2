---
name: frontend-phase2
description: Execute workstream 10 of IMPROVEMENT_PLAN.md — portfolio allocation charts, gain/loss display, a settings page with risk profile that personalizes recommendations, deep-linkable stock pages, mobile responsiveness, and Playwright E2E tests. Use when asked for the next round of frontend features or UI improvements.
---

# Frontend phase 2

Read **workstream 10 in `IMPROVEMENT_PLAN.md`** first. Verify every feature in the browser preview (backend :5001, frontend :3000, demo user `demo@insightfolio.com` / `DemoPass123!`). Note: gain/loss display (step 2) depends on `/portfolio-accounting` having landed — check whether `/holdings/{user_id}` returns `avg_cost` before starting it; if not, skip step 2 and say so.

## Steps
1. **Allocation view** (Portfolio page): donut or stacked-bar breakdown of holdings value by `asset_class` and by sector. Holdings payload needs `asset_class`/`sector` joined in — extend the `/holdings/{user_id}` response if missing. Reuse the existing chart approach in `BalanceSection` for visual consistency; use the class labels/colors from `frontend/src/utils/assetClasses.ts`.
2. **Gain/loss display** (needs workstream 7): unrealized P&L column in `HoldingsSection`, realized P&L on sell rows in `TransactionHistory`, total P&L stat in `BalanceSection`.
3. **Settings page**: new route + TopNav entry. Change password (add `PUT /users/me/password` backend endpoint: verify old password, hash new). Risk profile: migrate `User.risk_averse` (yes/no) to `risk_profile` (conservative/balanced/aggressive) with a migration script + signup default; expose in a `GET/PUT /users/me` endpoint; the Dashboard "Recommended Investments" risk picker initializes from it.
4. **Deep-linkable stock pages**: `/stocks/:symbol` route rendering the detail content (chart with range selector, stats, buy/sell, watchlist star) as a full page — extract shared content from `HoldingDetailModal` rather than duplicating. Cards keep the modal for quick view but link to the page (icon or symbol click).
5. **Mobile pass**: audit at 375px (preview_resize) — TopNav collapse/hamburger, 1-column stock grids, stacked or horizontally-scrollable tables, full-screen modals on small viewports. Fix the worst offenders; don't chase pixel perfection.
6. **E2E**: add Playwright (`frontend/e2e/`); one spec: signup (unique email) → search → buy → portfolio shows holding + updated balance → sell → watchlist add/remove → logout → protected route redirects. Runnable locally against dev servers; add as a CI job if `/infra-ci` has landed.

## Verify
- Allocation percentages sum to 100 and match holdings math for the demo user.
- Saved risk profile pre-selects the recommendations picker after re-login.
- Playwright spec passes; mobile viewport (375px) has no horizontal scroll on any page — screenshot key pages as proof.
