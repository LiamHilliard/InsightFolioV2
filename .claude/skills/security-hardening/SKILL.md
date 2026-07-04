---
name: security-hardening
description: Execute workstream 6 of IMPROVEMENT_PLAN.md — remove unauthenticated legacy endpoints, admin-gate ops endpoints (/score, /market-data/update, /seed_database), lock down CORS and the JWT secret, and add login rate limiting. Use when asked to harden or secure the backend API.
---

# Security hardening

Read **workstream 6 in `IMPROVEMENT_PLAN.md`** first — it lists the verified holes with line references. All in `backend/flask_app/app/routes.py` and `app/__init__.py`.

## Steps
1. **Delete legacy unauthenticated routes**: `POST /transactions` (~line 226, arbitrary transaction for any user by email — the real path is `/transactions/execute`), `POST /users` (~194, real path `/signup`), `POST /stocks` (~206). Grep `frontend/src/` first to confirm nothing calls them (search for `'/transactions'` POST usages, `'/users'`, `'/stocks'`). Remove or admin-gate `GET /yahoo/<symbol>` (open proxy).
2. **Admin gate decorator**: factor the existing `X-CRON-SECRET` check from `/cron/daily` into a reusable decorator (secret from env, constant-time compare). Apply to `POST /score`, `POST /market-data/update`, `POST /market-data/{symbol}/populate`. `POST /seed_database`: allow only when `app.debug` is true or the admin secret is supplied.
3. **Config hardening** (`app/__init__.py`): CORS origins from `CORS_ORIGINS` env (default `http://localhost:3000`), not `CORS(app)` wide open. If not in debug mode and `JWT_SECRET_KEY` is unset/default, raise at startup.
4. **Rate limiting**: add Flask-Limiter (`requirements.txt`), limit `/login`, `/signup`, `/refresh` (~10/min/IP, in-memory storage). Make limits configurable/disabled under pytest.
5. **Do not** start the httpOnly-cookie migration here — it's flagged as a separately-scoped stretch item.

## Verify
- pytest in `backend/flask_app/tests/`: each gated endpoint returns 401/403 without credentials/secret and works with them; removed routes 404.
- Run the frontend flow (login, trade, watchlist, dashboard sections) against the hardened backend in the browser preview — nothing regresses (frontend calls only public + JWT routes).
- Confirm app refuses to boot with `FLASK_DEBUG=0` and no `JWT_SECRET_KEY`.
