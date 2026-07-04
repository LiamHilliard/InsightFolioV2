from datetime import datetime
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from flask_app.app.scoring import (
    QlibConfig,
    _extract_predictions,
    _parse_symbols,
    _resolve_symbols,
    _QLIB_STATE,
    ensure_qlib_initialized,
    format_scores,
    load_config_from_env,
    run_scoring_workflow,
    train_model,
)


def test_parse_symbols_handles_string_and_default():
    assert _parse_symbols("AAPL,MSFT") == ["AAPL", "MSFT"]
    assert _parse_symbols(["AAPL"]) == ["AAPL"]
    assert _parse_symbols(None) == []


def test_load_config_from_env(monkeypatch):
    monkeypatch.setenv("QLIB_SYMBOLS", "SPY,QQQ")
    cfg = load_config_from_env()
    assert cfg.symbols == ["SPY", "QQQ"]
    assert cfg.region == "US"


@patch("flask_app.app.scoring._validation_labels")
@patch("flask_app.app.scoring.train_model")
@patch("flask_app.app.scoring.build_dataset")
@patch("flask_app.app.scoring.compute_segments")
@patch("flask_app.app.scoring.ensure_qlib_initialized")
def test_run_scoring_workflow(
    mock_init, mock_segments, mock_build_dataset, mock_train_model, mock_valid_labels
):
    index = pd.MultiIndex.from_tuples(
        [(datetime(2024, 1, 1), "AAPL"), (datetime(2024, 1, 1), "MSFT")]
    )
    mock_segments.return_value = {
        "train": ("2020-01-01", "2020-06-30"),
        "valid": ("2020-07-01", "2020-09-30"),
        "test": ("2020-10-01", "2020-12-31"),
    }
    mock_build_dataset.return_value = MagicMock()
    mock_valid_labels.return_value = pd.Series([0.01, 0.02], index=index)
    model = MagicMock()
    model.predict.return_value = pd.Series([0.1, 0.2], index=index)
    mock_train_model.return_value = model

    config = QlibConfig(
        provider_uri="/tmp/qlib_data",
        region="US",
        symbols=["AAPL", "MSFT"],
        start_date="2020-01-01",
        end_date="2020-12-31",
        train_end_date="2020-06-30",
    )

    response = run_scoring_workflow(config, models=["lgb"])
    assert mock_init.called
    assert mock_build_dataset.called
    assert mock_train_model.called
    assert response["models"]["lgb"]["status"] == "ok"
    assert response["segments"]["train"] == ["2020-01-01", "2020-06-30"]
    assert len(response["ensemble"]["results"]) == 2
    assert len(response["results"]) == 2


@patch("flask_app.app.scoring._serialize_timestamp", lambda value: "2024-01-01")
def test_format_scores_handles_series_and_dataframe():
    series = pd.Series([0.5], index=[(datetime(2024, 1, 1), "AAPL")])
    df = pd.DataFrame({"score": [0.7]}, index=[(datetime(2024, 1, 1), "MSFT")])

    series_scores = format_scores(series)
    df_scores = format_scores(df)

    assert series_scores[0]["symbol"] == "AAPL"
    assert series_scores[0]["score"] == 0.5
    assert df_scores[0]["symbol"] == "MSFT"
    assert df_scores[0]["score"] == 0.7


@patch("flask_app.app.scoring.qlib.init")
def test_ensure_qlib_initialized_runs_once(mock_init):
    config = QlibConfig(
        provider_uri="/tmp/qlib_data",
        region="CN",
        symbols=["AAA"],
        start_date="2020-01-01",
        end_date="2020-12-31",
        train_end_date="2020-06-30",
    )

    try:
        ensure_qlib_initialized(config)
        ensure_qlib_initialized(config)
    finally:
        _QLIB_STATE.initialized = False

    assert mock_init.call_count == 1


@patch("flask_app.app.scoring.D.list_instruments", create=True)
def test_resolve_symbols_prefers_config(mock_list):
    config = QlibConfig(
        provider_uri="/tmp/qlib_data",
        region="US",
        symbols=["AAA", "BBB"],
        start_date="2020-01-01",
        end_date="2020-12-31",
        train_end_date="2020-06-30",
    )
    symbols = _resolve_symbols(config)
    mock_list.assert_not_called()
    assert symbols == ["AAA", "BBB"]


@patch("flask_app.app.scoring.D.instruments", create=True)
@patch("flask_app.app.scoring.D.list_instruments", create=True)
def test_resolve_symbols_fetches_from_provider(mock_list, mock_instruments):
    mock_list.return_value = ["CCC", "DDD"]
    config = QlibConfig(
        provider_uri="/tmp/qlib_data",
        region="US",
        symbols=[],
        start_date="2020-01-01",
        end_date="2020-12-31",
        train_end_date="2020-06-30",
    )
    symbols = _resolve_symbols(config)
    mock_list.assert_called_once()
    assert symbols == ["CCC", "DDD"]


@patch("flask_app.app.scoring.D.instruments", create=True)
@patch("flask_app.app.scoring.D.list_instruments", return_value=[], create=True)
def test_resolve_symbols_raises_when_provider_empty(mock_list, mock_instruments):
    config = QlibConfig(
        provider_uri="/tmp/qlib_data",
        region="US",
        symbols=[],
        start_date="2020-01-01",
        end_date="2020-12-31",
        train_end_date="2020-06-30",
    )
    with pytest.raises(ValueError):
        _resolve_symbols(config)
    mock_list.assert_called_once()


def test_extract_predictions_rejects_invalid_type():
    with pytest.raises(TypeError):
        list(_extract_predictions(123))  # force evaluation


def test_train_model_wraps_missing_lightgbm(monkeypatch):
    class BrokenModel:
        def __init__(self, *args, **kwargs):
            raise NotImplementedError("no backend")
    monkeypatch.setattr("flask_app.app.scoring.LGBModel", BrokenModel)

    with pytest.raises(RuntimeError) as excinfo:
        train_model(MagicMock())

    assert "Model backend for 'lgb' is not available" in str(excinfo.value)
