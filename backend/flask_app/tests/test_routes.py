from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest

from flask_app.app.models import Account, Holding, MarketData, Score, Stock, Transaction


@patch("flask_app.app.scoring.run_scoring_workflow")
def test_score_endpoint_uses_payload_config(mock_run_scoring_workflow, client, db_session):
    stock = Stock(symbol="AAPL", company="Apple", price=Decimal("100.0"), quantity=1)
    db_session.add(stock)
    db_session.commit()

    results = [{"symbol": "AAPL", "score": 0.1, "timestamp": "2024-01-01"}]
    mock_run_scoring_workflow.return_value = {
        "config": {"symbols": ["AAPL"], "region": "US"},
        "segments": {
            "train": ["2020-01-01", "2020-06-30"],
            "valid": ["2020-07-01", "2020-09-30"],
            "test": ["2020-10-01", "2020-12-31"],
        },
        "models": {"lgb": {"status": "ok", "validation": {"ic": 0.1}, "results": results}},
        "ensemble": {"weighting": "validation_ic", "weights": {"lgb": 1.0}, "results": results},
        "results": results,
    }

    response = client.post("/score", json={"config": {"symbols": ["AAPL"], "region": "US"}})

    assert response.status_code == 200
    payload = response.get_json()
    assert mock_run_scoring_workflow.called
    assert mock_run_scoring_workflow.call_args[0][0].symbols == ["AAPL"]
    assert payload["errors"] == {}
    assert payload["saved_to_db"] == 2  # one lgb row + one ensemble row
    report = payload["asset_classes"]["custom"]
    assert report["ensemble"]["results"][0]["symbol"] == "AAPL"


@patch("flask_app.app.scoring.run_scoring_workflow", side_effect=RuntimeError("boom"))
def test_score_endpoint_handles_errors(mock_run_scoring_workflow, client):
    response = client.post("/score", json={"config": {"symbols": ["AAPL"]}})
    assert response.status_code == 500
    payload = response.get_json()
    assert payload["error"] == "Scoring failed for every asset class"
    assert payload["details"] == {"custom": "boom"}


def test_search_returns_enriched_results(client, db_session, monkeypatch):
    stock = Stock(symbol="LOOK", company="Looker", price=Decimal("10.2"), quantity=1)
    db_session.add(stock)
    db_session.commit()
    db_session.add_all(
        [
            MarketData(instrument="LOOK", datetime=datetime(2024, 1, 1), open=10, high=10, low=10, close=Decimal("10.0"), volume=100),
            MarketData(instrument="LOOK", datetime=datetime(2024, 1, 2), open=10, high=10.3, low=10, close=Decimal("10.2"), volume=100),
        ]
    )
    db_session.commit()

    monkeypatch.setattr("flask_app.app.routes.search_stocks", lambda **kwargs: [stock])

    resp = client.post("/search", json={"text": "LO"})
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload[0]["symbol"] == "LOOK"
    assert payload[0]["change"] == pytest.approx(0.2)
    assert payload[0]["change_pct"] == pytest.approx(2.0)


def test_popular_stocks_orders_by_turnover(client, db_session, user_factory):
    user = user_factory(email="turn@example.com")
    stock_low = Stock(symbol="LOW", company="Low Inc", price=Decimal("5.0"), quantity=1)
    stock_high = Stock(symbol="HIGH", company="High Inc", price=Decimal("15.0"), quantity=1)
    db_session.add_all([stock_low, stock_high])
    db_session.commit()

    db_session.add_all(
        [
            Transaction(user_id=user.user_id, stock_id=stock_low.stock_id, transaction_type="buy", quantity_transac=1, price_transac=Decimal("5.0")),
            Transaction(user_id=user.user_id, stock_id=stock_high.stock_id, transaction_type="buy", quantity_transac=3, price_transac=Decimal("15.0")),
        ]
    )
    db_session.add(Score(stock_id=stock_high.stock_id, growth=1.0))
    db_session.commit()

    resp = client.get("/popular?limit=2")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert [item["symbol"] for item in payload] == ["HIGH", "LOW"]
    assert payload[0]["turnover"] > payload[1]["turnover"]


def test_popular_stocks_fallback_uses_prices(client, db_session):
    pricey = Stock(symbol="PRC", company="Pricey", price=Decimal("20.0"), quantity=1)
    cheap = Stock(symbol="CHP", company="Cheap", price=Decimal("1.0"), quantity=1)
    db_session.add_all([pricey, cheap])
    db_session.commit()

    resp = client.get("/popular?limit=1")
    payload = resp.get_json()
    assert payload[0]["symbol"] == "PRC"
    assert payload[0]["turnover"] == 0.0


def _add_scored_instruments(db_session):
    """One instrument per asset class, each with an ensemble score."""
    instruments = {
        "equity": Stock(symbol="EQ1", company="Equity Co", price=Decimal("50.0"), quantity=1, asset_class="equity"),
        "etf": Stock(symbol="ETF1", company="Fund Co", price=Decimal("40.0"), quantity=1, asset_class="etf"),
        "bond": Stock(symbol="BND1", company="Bond Co", price=Decimal("30.0"), quantity=1, asset_class="bond"),
        "reit": Stock(symbol="RE1", company="REIT Co", price=Decimal("20.0"), quantity=1, asset_class="reit"),
        "commodity": Stock(symbol="CMD1", company="Gold Co", price=Decimal("25.0"), quantity=1, asset_class="commodity"),
        "crypto": Stock(symbol="BTC-USD", company="Bitcoin", price=Decimal("60000.0"), quantity=1, asset_class="crypto"),
    }
    db_session.add_all(instruments.values())
    db_session.commit()
    scores = {"equity": 0.5, "etf": 0.3, "bond": 0.1, "reit": 0.2, "commodity": 0.15, "crypto": 0.9}
    db_session.add_all(
        Score(stock_id=instruments[cls].stock_id, growth=scores[cls], model_name="ensemble")
        for cls in instruments
    )
    db_session.commit()
    return instruments


def test_recommendations_conservative_excludes_crypto(client, db_session):
    _add_scored_instruments(db_session)

    resp = client.get("/recommendations?risk=conservative&limit=10")
    assert resp.status_code == 200
    payload = resp.get_json()
    symbols = [item["symbol"] for item in payload]

    # Conservative profile: bonds/funds/REITs/equities only, even though
    # crypto has the highest score in the DB.
    assert "BTC-USD" not in symbols
    assert "CMD1" not in symbols
    assert set(symbols) == {"EQ1", "ETF1", "BND1", "RE1"}
    # Ordered by composite (return percentile + risk fit + horizon fit)
    # descending: the fund wins on all-round fit even though the equity has
    # the higher raw ML score.
    assert symbols == ["ETF1", "EQ1", "BND1", "RE1"]
    assert payload[0]["ml_score"] == 0.3
    assert payload[0]["composite_score"] == pytest.approx(0.6977, abs=1e-3)
    assert all(0.0 <= item["composite_score"] <= 1.0 for item in payload)


def test_recommendations_aggressive_includes_crypto(client, db_session):
    _add_scored_instruments(db_session)

    resp = client.get("/recommendations?risk=aggressive&limit=10")
    symbols = [item["symbol"] for item in resp.get_json()]
    assert "BTC-USD" in symbols
    assert "BND1" not in symbols


def test_recommendations_defaults_to_balanced_and_works_unscored(client, db_session):
    # No Score rows at all: ranking runs on risk + horizon fit alone
    db_session.add_all([
        Stock(symbol="EQA", company="A", price=Decimal("10.0"), quantity=1, asset_class="equity"),
        Stock(symbol="EQB", company="B", price=Decimal("99.0"), quantity=1, asset_class="equity"),
        Stock(symbol="BNDA", company="C", price=Decimal("20.0"), quantity=1, asset_class="bond"),
    ])
    db_session.commit()

    resp = client.get("/recommendations?limit=3")
    assert resp.status_code == 200
    payload = resp.get_json()
    symbols = [item["symbol"] for item in payload]
    assert set(symbols) == {"EQA", "EQB", "BNDA"}
    assert all("ml_score" not in item for item in payload)
    assert all("composite_score" in item for item in payload)


def test_recommendations_rejects_unknown_risk(client):
    resp = client.get("/recommendations?risk=yolo")
    assert resp.status_code == 400
    assert "options" in resp.get_json()


def test_recommendations_rejects_unknown_horizon(client):
    resp = client.get("/recommendations?horizon=forever")
    assert resp.status_code == 400
    assert resp.get_json()["options"] == ["long", "medium", "short"]


def test_recommendations_horizon_changes_class_mix(client, db_session):
    _add_scored_instruments(db_session)

    # Aggressive + short: pure fast movers — no bonds, no broad funds
    symbols = [
        item["symbol"]
        for item in client.get("/recommendations?risk=aggressive&horizon=short&limit=10").get_json()
    ]
    assert "BND1" not in symbols
    assert "ETF1" not in symbols
    assert "BTC-USD" in symbols
    assert "CMD1" in symbols

    # Aggressive + long: diversified funds come back into the mix
    symbols = [
        item["symbol"]
        for item in client.get("/recommendations?risk=aggressive&horizon=long&limit=10").get_json()
    ]
    assert "ETF1" in symbols

    # Conservative + short: still never crypto or commodities
    symbols = [
        item["symbol"]
        for item in client.get("/recommendations?risk=conservative&horizon=short&limit=10").get_json()
    ]
    assert "BTC-USD" not in symbols
    assert "CMD1" not in symbols


def test_recommendations_default_horizon_is_medium(client, db_session):
    _add_scored_instruments(db_session)

    implicit = client.get("/recommendations?risk=conservative&limit=10").get_json()
    explicit = client.get("/recommendations?risk=conservative&horizon=medium&limit=10").get_json()
    assert implicit == explicit


def test_recommendations_volatility_ranks_within_class(client, db_session):
    # Two equities with identical ensemble scores; only realized volatility
    # differs (flat closes vs alternating closes).
    calm = Stock(symbol="CALM", company="Calm Co", price=Decimal("100.0"), quantity=1, asset_class="equity")
    wild = Stock(symbol="WILD", company="Wild Co", price=Decimal("100.0"), quantity=1, asset_class="equity")
    db_session.add_all([calm, wild])
    db_session.commit()
    db_session.add_all([
        Score(stock_id=calm.stock_id, growth=0.5, model_name="ensemble"),
        Score(stock_id=wild.stock_id, growth=0.5, model_name="ensemble"),
    ])
    for day in range(35):
        stamp = datetime(2024, 1, 1) + timedelta(days=day)
        calm_close = Decimal("100.0")
        wild_close = Decimal("110.0") if day % 2 else Decimal("100.0")
        db_session.add_all([
            MarketData(instrument="CALM", datetime=stamp, open=calm_close, high=calm_close, low=calm_close, close=calm_close, volume=100),
            MarketData(instrument="WILD", datetime=stamp, open=wild_close, high=wild_close, low=wild_close, close=wild_close, volume=100),
        ])
    db_session.commit()

    conservative = [
        item["symbol"]
        for item in client.get("/recommendations?risk=conservative&limit=10").get_json()
    ]
    aggressive = [
        item["symbol"]
        for item in client.get("/recommendations?risk=aggressive&limit=10").get_json()
    ]
    assert conservative == ["CALM", "WILD"]
    assert aggressive == ["WILD", "CALM"]


def test_execute_transaction_buy_flow(client, db_session, user_factory, auth_header):
    user = user_factory(email="routebuyer@example.com")
    account = Account(user_id=user.user_id, balance=Decimal("30.0"))
    stock = Stock(symbol="RTBUY", company="Route Buy", price=Decimal("5.0"), quantity=1)
    db_session.add_all([account, stock])
    db_session.commit()

    headers = auth_header(user.user_id)
    resp = client.post(
        "/transactions/execute",
        json={"stock_id": stock.stock_id, "transaction_type": "buy", "quantity": 2},
        headers=headers,
    )

    assert resp.status_code == 201
    payload = resp.get_json()
    assert payload["transaction_type"] == "buy"
    assert payload["new_balance"] == 20.0

    holding = Holding.query.filter_by(user_id=user.user_id, stock_id=stock.stock_id).one()
    assert holding.quantity == 2
