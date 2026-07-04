---
name: compare-prediction-models
description: Execute workstream 4 of IMPROVEMENT_PLAN.md — add multiple Qlib prediction models (XGBoost, CatBoost, linear, optional PyTorch models) alongside LightGBM, evaluate them with IC metrics, and serve a combined ensemble score. Use when asked to try different prediction models or combine/compare model scores.
---

# Multi-model Qlib predictions + ensemble

Read **workstream 4 in `IMPROVEMENT_PLAN.md`** first. Run `/extend-training-window` before this — honest model comparison needs the disjoint valid/test splits it introduces. Python 3.12 venv required.

## Context
- `backend/flask_app/app/scoring.py` trains a single `LGBModel` on Alpha158. `/score` in `routes.py` persists predictions to `Score`; `/stockbyscore` serves rankings.

## Steps
1. **Model registry**: map name → factory for Qlib contrib models. Start with `lgb` (current), `xgboost` (`qlib.contrib.model.xgboost.XGBModel`), `catboost`, `linear` — check each dependency imports in the venv before wiring it in; skip gracefully with a clear message if missing. PyTorch models (`mlp`, `lstm`, `gru`, `alstm`) are optional extras — heavier, and need care on macOS.
2. **Config-driven runs**: `run_scoring_workflow(models=[...])` trains each model on the *same* dataset/segments; `POST /score` accepts `{"models": [...]}` (default `["lgb"]`-plus-whatever is installed).
3. **Evaluation harness**: per model, compute IC, Rank IC, ICIR on the **validation** segment (daily cross-sectional correlation of predictions vs. next-period returns); include metrics in the `/score` response and logs. Optional: Qlib `TopkDropoutStrategy` backtest on the test segment.
4. **Ensemble**: z-score each model's predictions cross-sectionally per day; combine equal-weight first, then validation-IC-weighted. Persist per-model rows and an `ensemble` row using the `model_name` column on `Score`.
5. **Serving**: `/stockbyscore` defaults to `model_name='ensemble'`, supports `?model=`; keep the existing no-scores fallback.

## Verify
- One `/score` call trains ≥2 models and returns per-model validation IC.
- `/stockbyscore` ranks by ensemble; `?model=lgb` matches single-model behavior.
- Add pytest coverage for the ensemble math (z-scoring, weighting) with synthetic predictions.
