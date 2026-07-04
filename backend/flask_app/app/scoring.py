import multiprocessing
import os
import platform
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

if platform.system() == "Darwin":
    try:
        multiprocessing.set_start_method("fork", force=True)
    except RuntimeError:
        pass

os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")

import importlib.util

import pandas as pd
import qlib
from qlib.config import REG_CN, REG_US
from qlib.contrib.data.handler import Alpha158
from qlib.contrib.model.gbdt import LGBModel
from qlib.data import D
from qlib.data.dataset import DatasetH
from qlib.data.dataset.handler import DataHandlerLP

from .ensemble import combine_predictions, evaluate_predictions, ic_weights


TRAIN_RATIO = 0.8
VALID_RATIO = 0.1
TRAINING_YEARS = 5

ENSEMBLE_NAME = "ensemble"


def _make_lgb():
    return LGBModel(loss="mse", verbose=-1)


def _make_xgboost():
    from qlib.contrib.model.xgboost import XGBModel

    return XGBModel()


def _make_catboost():
    from qlib.contrib.model.catboost_model import CatBoostModel

    # No verbosity params here: qlib's fit() sets verbose_eval itself and
    # catboost rejects conflicting settings. allow_writing_files stops
    # catboost from dumping a catboost_info/ dir into the cwd.
    return CatBoostModel(loss="RMSE", allow_writing_files=False)


def _make_linear():
    from qlib.contrib.model.linear import LinearModel

    class _NaNSafeLinearModel(LinearModel):
        # Alpha158 keeps NaN features at inference time; X @ coef then turns
        # any row with a missing feature into a NaN prediction. Fill with 0
        # so every instrument still gets a finite score.
        def predict(self, dataset: DatasetH, segment="test"):
            if self.coef_ is None:
                raise ValueError("model is not fitted yet!")
            x_test = dataset.prepare(
                segment, col_set="feature", data_key=DataHandlerLP.DK_I
            ).fillna(0.0)
            return pd.Series(
                x_test.values @ self.coef_ + self.intercept_, index=x_test.index
            )

    return _NaNSafeLinearModel(estimator="ols")


# name -> (underlying dependency to check, factory). Registry order is the
# default training order; PyTorch models are intentionally left out (heavy,
# fragile on macOS) — add them here behind a torch check if needed.
MODEL_REGISTRY = {
    "lgb": ("lightgbm", _make_lgb),
    "xgboost": ("xgboost", _make_xgboost),
    "catboost": ("catboost", _make_catboost),
    "linear": ("sklearn", _make_linear),
}


def model_available(name: str) -> bool:
    if name not in MODEL_REGISTRY:
        return False
    dependency, _ = MODEL_REGISTRY[name]
    return importlib.util.find_spec(dependency) is not None


def available_models() -> List[str]:
    return [name for name in MODEL_REGISTRY if model_available(name)]


def resolve_models(requested: Optional[List[str]] = None) -> Tuple[List[str], Dict[str, str]]:
    """Validate a requested model list against the registry.

    Returns (runnable_models, skipped) where skipped maps model name to the
    reason it can't run. With no request, defaults to every installed model.
    """
    if not requested:
        return available_models(), {}

    runnable: List[str] = []
    skipped: Dict[str, str] = {}
    for name in requested:
        if name not in MODEL_REGISTRY:
            skipped[name] = (
                f"Unknown model '{name}'. Available: {', '.join(MODEL_REGISTRY)}."
            )
        elif not model_available(name):
            dependency, _ = MODEL_REGISTRY[name]
            skipped[name] = (
                f"Dependency '{dependency}' is not installed in the venv; "
                f"install it to enable the '{name}' model."
            )
        else:
            runnable.append(name)
    return runnable, skipped


@dataclass
class QlibConfig:
    """Configuration used to drive the Qlib scoring workflow."""

    provider_uri: str
    region: str          # "CN" or "US" (mapped to REG_CN / REG_US)
    symbols: Optional[List[str]]   # list of instruments to score; if empty we auto-discover from provider
    start_date: str
    end_date: str
    # Optional explicit segment boundaries; when None they are computed
    # proportionally (80/10/10) from the trading calendar in compute_segments.
    train_end_date: Optional[str] = None
    valid_end_date: Optional[str] = None


class _QlibState:
    def __init__(self) -> None:
        self.initialized: bool = False


_QLIB_STATE = _QlibState()


def _parse_symbols(raw_symbols: Optional[Union[str, List[str]]]) -> List[str]:
    """
    Accept:
      - None       -> empty list (will trigger auto-discovery from provider)
      - "A,B,C"    -> ["A", "B", "C"]
      - ["A", "B"] -> ["A", "B"]
    """
    if raw_symbols is None:
        return []
    if isinstance(raw_symbols, str):
        return [symbol.strip() for symbol in raw_symbols.split(",") if symbol.strip()]
    return raw_symbols


def load_config_from_env(overrides: Optional[Dict[str, Any]] = None) -> QlibConfig:
    overrides = overrides or {}

    # 👇 default to your custom provider
    default_data_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "qlib_data"
    )
    provider_uri = overrides.get("provider_uri") or os.getenv(
        "QLIB_DATA_PATH", default_data_path
    )

    # Region string; we map it to REG_CN / REG_US in ensure_qlib_initialized
    region = (overrides.get("region") or os.getenv("QLIB_REGION", "US")).upper()

    # Symbols must be present in your custom dataset ("A", "ABC", etc.)
    symbols = _parse_symbols(overrides.get("symbols") or os.getenv("QLIB_SYMBOLS"))

    # Time window: rolling TRAINING_YEARS-year window ending today unless overridden
    today = date.today()
    default_end = today.isoformat()
    try:
        default_start = today.replace(year=today.year - TRAINING_YEARS).isoformat()
    except ValueError:  # Feb 29 with no leap-year counterpart
        default_start = today.replace(year=today.year - TRAINING_YEARS, day=28).isoformat()
    start_date = overrides.get("start_date") or os.getenv("QLIB_START_DATE", default_start)
    end_date = overrides.get("end_date") or os.getenv("QLIB_END_DATE", default_end)

    # Segment boundaries default to None -> computed 80/10/10 from the trading calendar
    train_end_date = overrides.get("train_end_date") or os.getenv("QLIB_TRAIN_END_DATE")
    valid_end_date = overrides.get("valid_end_date") or os.getenv("QLIB_VALID_END_DATE")

    return QlibConfig(
        provider_uri=provider_uri,
        region=region,
        symbols=symbols,
        start_date=start_date,
        end_date=end_date,
        train_end_date=train_end_date,
        valid_end_date=valid_end_date,
    )


def ensure_qlib_initialized(config: QlibConfig) -> None:
    if _QLIB_STATE.initialized:
        return

    # Map region string -> actual region config
    region_conf = REG_CN if config.region == "CN" else REG_US

    qlib.init(
        provider_uri=os.path.expanduser(config.provider_uri),
        region=region_conf,
    )
    _QLIB_STATE.initialized = True


def compute_segments(config: QlibConfig) -> Dict[str, Tuple[str, str]]:
    """
    Compute disjoint train/valid/test segments from the trading calendar.

    Defaults to proportional splits (80% train / 10% valid / 10% test) over the
    trading days actually available in [start_date, end_date]. Explicit
    train_end_date / valid_end_date on the config override the boundaries.
    Requires qlib to be initialized.
    """
    calendar = D.calendar(start_time=config.start_date, end_time=config.end_date, freq="day")
    if len(calendar) < 30:
        raise ValueError(
            f"Only {len(calendar)} trading days available between "
            f"{config.start_date} and {config.end_date}; need at least 30 to split. "
            "Run the data pipeline to backfill history."
        )
    dates = [pd.Timestamp(ts).strftime("%Y-%m-%d") for ts in calendar]

    if config.train_end_date:
        train_end = config.train_end_date
    else:
        train_end = dates[int(len(dates) * TRAIN_RATIO) - 1]

    remaining = [d for d in dates if d > train_end]
    if not remaining:
        raise ValueError(
            f"train_end_date {train_end} leaves no trading days for validation/test."
        )

    if config.valid_end_date:
        valid_end = config.valid_end_date
    else:
        valid_ratio_of_rest = VALID_RATIO / (1 - TRAIN_RATIO)
        valid_count = max(1, int(len(remaining) * valid_ratio_of_rest))
        valid_end = remaining[min(valid_count, len(remaining)) - 1]

    test_dates = [d for d in remaining if d > valid_end]
    if not test_dates:
        raise ValueError(
            f"valid_end_date {valid_end} leaves no trading days for the test segment."
        )

    return {
        "train": (dates[0], train_end),
        "valid": (remaining[0], valid_end),
        "test": (test_dates[0], dates[-1]),
    }


def build_dataset(
    config: QlibConfig,
    symbols: List[str],
    segments: Optional[Dict[str, Tuple[str, str]]] = None,
) -> DatasetH:
    """
    Build an Alpha158-based dataset over your chosen instruments.
    Assumes your provider has at least OHLCV (which you do).
    """
    segments = segments or compute_segments(config)
    handler = Alpha158(
        instruments=symbols,
        start_time=config.start_date,
        end_time=config.end_date,
        fit_start_time=segments["train"][0],
        fit_end_time=segments["train"][1],
    )
    return DatasetH(handler=handler, segments=segments)


def train_model(dataset: DatasetH, model_name: str = "lgb"):
    runnable, skipped = resolve_models([model_name])
    if not runnable:
        raise RuntimeError(skipped[model_name])
    _, factory = MODEL_REGISTRY[model_name]
    try:
        model = factory()
    except NotImplementedError as exc:
        raise RuntimeError(
            f"Model backend for '{model_name}' is not available "
            "(on macOS, lightgbm also needs libomp)."
        ) from exc
    model.fit(dataset)
    return model


def _as_series(data: Union[pd.Series, pd.DataFrame]) -> pd.Series:
    if isinstance(data, pd.DataFrame):
        return data.iloc[:, 0]
    return data


def _validation_labels(dataset: DatasetH) -> pd.Series:
    labels = dataset.prepare("valid", col_set="label", data_key=DataHandlerLP.DK_L)
    return _as_series(labels)


def _extract_predictions(
    predictions: Union[pd.Series, pd.DataFrame]
) -> Iterable[Tuple[Union[str, Tuple[str, datetime]], float]]:
    if isinstance(predictions, pd.Series):
        return predictions.items()
    if isinstance(predictions, pd.DataFrame):
        first_col = predictions.columns[0]
        return predictions[first_col].items()
    raise TypeError("Predictions must be a pandas Series or DataFrame")


def _serialize_timestamp(value: Any) -> str:
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def format_scores(
    predictions: Union[pd.Series, pd.DataFrame]
) -> List[Dict[str, Union[str, float]]]:
    scores: List[Dict[str, Union[str, float]]] = []
    for index, score in _extract_predictions(predictions):
        if isinstance(index, tuple) and len(index) >= 2:
            timestamp, symbol = index[0], index[1]
        else:
            symbol, timestamp = index, datetime.utcnow()
        scores.append(
            {
                "symbol": str(symbol),
                "score": float(score),
                "timestamp": _serialize_timestamp(timestamp),
            }
        )
    return scores


def run_scoring_workflow(
    config: Optional[QlibConfig] = None,
    models: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Train the requested models on one shared dataset, evaluate each on the
    validation segment, and build an IC-weighted ensemble of their test
    predictions.
    """
    config = config or load_config_from_env()
    ensure_qlib_initialized(config)

    model_names, skipped = resolve_models(models)
    if not model_names:
        detail = "; ".join(skipped.values()) if skipped else "no model backends installed"
        raise RuntimeError(f"No runnable models: {detail}")

    symbols = _resolve_symbols(config)
    segments = compute_segments(config)
    dataset = build_dataset(config, symbols, segments)
    valid_labels = _validation_labels(dataset)

    model_reports: Dict[str, Dict[str, Any]] = {
        name: {"status": "skipped", "reason": reason} for name, reason in skipped.items()
    }
    test_predictions: Dict[str, pd.Series] = {}
    validation_ics: Dict[str, float] = {}

    for name in model_names:
        try:
            model = train_model(dataset, name)
            valid_pred = _as_series(model.predict(dataset, segment="valid"))
            test_pred = _as_series(model.predict(dataset, segment="test"))
        except Exception as exc:  # keep going: one bad model shouldn't kill the run
            model_reports[name] = {
                "status": "failed",
                "reason": str(exc) or exc.__class__.__name__,
            }
            continue

        metrics = evaluate_predictions(valid_pred, valid_labels)
        test_predictions[name] = test_pred
        validation_ics[name] = metrics["ic"]
        model_reports[name] = {
            "status": "ok",
            "validation": metrics,
            "results": format_scores(test_pred),
        }

    if not test_predictions:
        failures = "; ".join(
            f"{name}: {report['reason']}" for name, report in model_reports.items()
        )
        raise RuntimeError(f"All models failed to train: {failures}")

    weights = ic_weights(validation_ics)
    ensemble_pred = combine_predictions(test_predictions, weights)
    ensemble_results = format_scores(ensemble_pred)

    return {
        "config": asdict(config),
        "segments": {name: list(bounds) for name, bounds in segments.items()},
        "models": model_reports,
        "ensemble": {
            "weighting": "validation_ic",
            "weights": weights,
            "results": ensemble_results,
        },
        # Kept for backward compatibility with existing consumers of /score.
        "model_name": ENSEMBLE_NAME,
        "results": ensemble_results,
    }


def _resolve_symbols(config: QlibConfig) -> List[str]:
    """
    Use configured symbols when provided; otherwise, discover instruments from the provider.
    """
    if config.symbols:
        return config.symbols

    instruments = D.list_instruments(
        instruments=D.instruments(market="all"),
        start_time=config.start_date,
        end_time=config.end_date,
        freq="day",
        as_list=True,
    )
    if not instruments:
        raise ValueError(
            "No instruments found in provider for the requested date range. "
            "Ensure QLIB_DATA_PATH is correct and the date window matches your data."
        )
    return [str(instr) for instr in instruments]
