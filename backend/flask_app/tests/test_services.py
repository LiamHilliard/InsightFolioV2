from decimal import Decimal

import pytest

from flask_app.app.models import Account, Holding, Stock
from flask_app.app.services import (
    process_transaction,
    search_stocks,
    upsert_stock,
    upsert_user,
)


def test_upsert_user_creates_and_updates(db_session):
    created = upsert_user(
        username="alice",
        email="alice@example.com",
        password_plain="secret",
        risk_averse="yes",
    )
    db_session.commit()
    first_hash = created.password

    updated = upsert_user(
        username="alice-renamed",
        email="alice@example.com",
        password_plain="newsecret",
        risk_averse="no",
    )
    db_session.commit()

    assert updated.user_id == created.user_id
    assert updated.username == "alice-renamed"
    assert updated.password != first_hash  # password re-hashed
    assert updated.risk_averse == "no"


def test_upsert_stock_creates_and_updates(db_session):
    stock = upsert_stock(
        symbol="AAA",
        company="Alpha",
        sector="Tech",
        sub_sector="Software",
        country="US",
        price=10.0,
        quantity=5,
    )
    db_session.commit()

    updated = upsert_stock(
        symbol="AAA",
        company="Alpha Inc.",
        sector="Technology",
        sub_sector="Software",
        country="USA",
        price=12.5,
        quantity=7,
    )
    db_session.commit()

    assert updated.stock_id == stock.stock_id
    assert updated.company == "Alpha Inc."
    assert float(updated.price) == 12.5
    assert updated.quantity == 7
    assert updated.country == "USA"
    assert updated.sector == "Technology"


def test_process_transaction_buy_updates_balance_and_holdings(db_session, user_factory):
    user = user_factory(email="buyer@example.com")
    stock = Stock(symbol="BUY", company="Buyer Corp", price=Decimal("10.0"), quantity=100)
    account = Account(user_id=user.user_id, balance=Decimal("50.0"))
    db_session.add_all([stock, account])
    db_session.commit()

    txn = process_transaction(user.user_id, stock.stock_id, "buy", 3)
    db_session.commit()

    updated_account = db_session.get(Account, user.user_id)
    holding = Holding.query.filter_by(user_id=user.user_id, stock_id=stock.stock_id).one()

    assert txn.transaction_type == "buy"
    assert holding.quantity == 3
    assert updated_account.balance == Decimal("20.0")


def test_process_transaction_sell_updates_balance_and_holdings(db_session, user_factory):
    user = user_factory(email="seller@example.com")
    stock = Stock(symbol="SELL", company="Seller Corp", price=Decimal("5.0"), quantity=100)
    account = Account(user_id=user.user_id, balance=Decimal("0.0"))
    db_session.add_all([stock, account])
    db_session.commit()

    holding = Holding(user_id=user.user_id, stock_id=stock.stock_id, quantity=4)
    db_session.add(holding)
    db_session.commit()

    txn = process_transaction(user.user_id, stock.stock_id, "sell", 3)
    db_session.commit()

    updated_account = db_session.get(Account, user.user_id)
    updated_holding = Holding.query.filter_by(user_id=user.user_id, stock_id=stock.stock_id).one()

    assert txn.transaction_type == "sell"
    assert updated_holding.quantity == 1
    assert updated_account.balance == Decimal("15.0")


def test_process_transaction_validates_balance(db_session, user_factory):
    user = user_factory(email="short@example.com")
    stock = Stock(symbol="SHORT", company="Short Funds", price=Decimal("20.0"), quantity=100)
    account = Account(user_id=user.user_id, balance=Decimal("10.0"))
    db_session.add_all([stock, account])
    db_session.commit()

    with pytest.raises(ValueError):
        process_transaction(user.user_id, stock.stock_id, "buy", 2)


def test_process_transaction_rejects_invalid_type(db_session, user_factory):
    user = user_factory(email="badtype@example.com")
    stock = Stock(symbol="TYPE", company="Type Co", price=Decimal("5.0"), quantity=100)
    account = Account(user_id=user.user_id, balance=Decimal("50.0"))
    db_session.add_all([stock, account])
    db_session.commit()

    with pytest.raises(ValueError):
        process_transaction(user.user_id, stock.stock_id, "hold", 1)


def test_search_stocks_respects_filters(db_session):
    stocks = [
        Stock(symbol="AAA", company="Alpha", country="USA", price=50.0, sector="Tech", sub_sector="Software"),
        Stock(symbol="BBB", company="Beta", country="Canada", price=10.0, sector="Finance", sub_sector="Banking"),
        Stock(symbol="AAC", company="Alpha Chips", country="USA", price=55.0, sector="Tech", sub_sector="Hardware"),
    ]
    db_session.add_all(stocks)
    db_session.commit()

    results = search_stocks(
        text="AA",
        country="USA",
        min_price=20,
        max_price=60,
        sector="Tech",
    )
    symbols = sorted([s.symbol for s in results])
    assert symbols == ["AAA", "AAC"]



def test_annualized_volatility_map(db_session):
    from datetime import datetime, timedelta
    import math
    import statistics

    from flask_app.app.models import MarketData
    from flask_app.app.services import _annualized_volatility_map

    closes = [100.0 + (i % 5) for i in range(40)]  # 40 closes, some movement
    for i, close in enumerate(closes):
        db_session.add(MarketData(
            instrument="VOL", datetime=datetime(2024, 1, 1) + timedelta(days=i),
            open=close, high=close, low=close, close=Decimal(str(close)), volume=100,
        ))
    # Too little history: omitted from the map
    for i in range(5):
        db_session.add(MarketData(
            instrument="THIN", datetime=datetime(2024, 1, 1) + timedelta(days=i),
            open=10, high=10, low=10, close=Decimal("10.0"), volume=100,
        ))
    db_session.commit()

    vol_map = _annualized_volatility_map(["VOL", "THIN"])
    assert "THIN" not in vol_map

    ordered = list(reversed(closes))  # newest first, as the helper consumes them
    returns = [ordered[i] / ordered[i + 1] - 1 for i in range(len(ordered) - 1)]
    expected = statistics.pstdev(returns) * math.sqrt(252)
    assert vol_map["VOL"] == pytest.approx(expected)


def test_horizon_fit_prefers_matching_bond_duration(db_session):
    from flask_app.app.services import _horizon_fit

    short_bond = Stock(symbol="SHY1", company="Short Bond", price=Decimal("50.0"),
                       quantity=1, asset_class="bond", duration=Decimal("2.0"))
    long_bond = Stock(symbol="TLT1", company="Long Bond", price=Decimal("50.0"),
                      quantity=1, asset_class="bond", duration=Decimal("15.0"))

    assert _horizon_fit(short_bond, "short") > _horizon_fit(long_bond, "short")
    assert _horizon_fit(long_bond, "long") > _horizon_fit(short_bond, "long")


def test_normalizers_degenerate_to_neutral():
    from flask_app.app.services import _min_max_normalize, _percentile_ranks

    assert _min_max_normalize({}) == {}
    assert _percentile_ranks({}) == {}
    assert _min_max_normalize({1: 3.0, 2: 3.0}) == {1: 0.5, 2: 0.5}
    assert _percentile_ranks({1: 3.0, 2: 3.0}) == {1: 0.5, 2: 0.5}
    assert _percentile_ranks({1: 3.0}) == {1: 0.5}


def test_profile_matrix_invariants():
    from flask_app.app.services import (
        PROFILE_MATRIX, RISK_LEVELS, TIME_HORIZONS, ASSET_CLASS_VOL_FALLBACK,
    )

    valid_classes = set(ASSET_CLASS_VOL_FALLBACK)
    expected_keys = {(r, h) for r in RISK_LEVELS for h in TIME_HORIZONS}
    assert set(PROFILE_MATRIX) == expected_keys
    for (risk, _horizon), weights in PROFILE_MATRIX.items():
        assert sum(weights.values()) == 10
        assert set(weights) <= valid_classes
        if risk == "conservative":
            assert "crypto" not in weights
