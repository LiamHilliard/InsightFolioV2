---
name: infra-ci
description: Execute workstream 9 of IMPROVEMENT_PLAN.md — GitHub Actions CI for both backend test suites and the frontend build, Alembic migrations replacing one-off scripts, and Docker/docker-compose for one-command startup. Use when asked about CI, migrations, or containerizing the app.
---

# Infra — CI, migrations, Docker

Read **workstream 9 in `IMPROVEMENT_PLAN.md`** first. Prerequisite: workstream 0 (Phase 1 must be committed — check `git log`; if the tree is still uncommitted, stop and surface that first).

## Steps
1. **CI** (`.github/workflows/ci.yml`), on push + PR:
   - Backend job: Python 3.12, cache pip, `pip install -r backend/requirements.txt`, run `python -m pytest tests/` and `python -m pytest flask_app/tests/` from `backend/`. pyqlib is heavy — if install time is painful, split into a fast job (pipeline tests, no qlib import) and a `slow`-marked scoring job.
   - Frontend job: Node LTS, cache npm, `npm ci`, `npm test -- --watchAll=false`, `npm run build` in `frontend/`.
2. **Alembic**: `pip install alembic`, init under `backend/flask_app/`, autogenerate a baseline from current models, then port the logic of `backend/scripts/migrate_asset_classes.py` and `migrate_score_provenance.py` into revision history (baseline can subsume them for fresh DBs; document `alembic stamp head` for existing dev DBs). Update CLAUDE.md: `alembic upgrade head` is the schema-change flow; `db.create_all()` remains only for brand-new dev DBs.
3. **Docker**: `backend/Dockerfile` (python:3.12-slim, install `libgomp1`/libomp for LightGBM, gunicorn entrypoint), `frontend/Dockerfile` (node build stage → nginx serve, `REACT_APP_API_URL` build arg), root `docker-compose.yml` with volumes for `app.db` and `qlib_data/`, env file for `JWT_SECRET_KEY`/API keys, seed instructions in the README.
4. **Optional**: pre-commit config (ruff for backend, eslint for frontend) once CI is green.

## Verify
- Push a branch: both CI jobs green.
- `docker compose up` from a clean checkout → backend on 5001, frontend on 3000, `/seed_database` + login with the demo user works.
- `alembic upgrade head` on a copy of an existing dev DB succeeds; a fresh DB via Alembic matches `db.create_all()` schema.
