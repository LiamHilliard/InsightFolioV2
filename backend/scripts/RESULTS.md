# Training-window comparison (workstream 3)

Generated 2026-07-02 by `scripts/compare_training_windows.py`.
Model: LGBModel on Alpha158, 30 app instruments. Metrics on the validation segment.

| Window | Train | Valid | Valid days | IC (mean) | ICIR | Rank IC (mean) |
|--------|-------|-------|-----------:|----------:|-----:|---------------:|
| old-1y (hardcoded 2024) | 2024-01-02 .. 2024-10-31 | 2024-11-01 .. 2024-11-30 | 20 | -0.0719 | -0.2399 | 0.0486 |
| new-5y (dynamic) | 2021-07-02 .. 2025-07-02 | 2025-07-03 .. 2025-12-30 | 125 | 0.0267 | 0.1009 | 0.0222 |

Notes:
- The old config trained on ~10 months of 2024 and reused its valid segment as test;
  here it is evaluated on a carved-out 2024-11 valid month for a fair comparison.
- The new config uses a rolling 5-year window ending today with disjoint 80/10/10 splits.
