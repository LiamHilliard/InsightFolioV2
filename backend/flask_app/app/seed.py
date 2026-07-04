import json
from pathlib import Path
from .extensions import db
from .models import User, Stock, MarketData, Account
from datetime import datetime

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def seed_database():
    stats = {"stocks": 0, "market_data": 0, "users": 0}

    stocks_file = DATA_DIR / "stocks.json"
    if stocks_file.exists():
        stocks = json.loads(stocks_file.read_text())
        for s in stocks:
            if not Stock.query.filter_by(symbol=s["symbol"]).first():
                db.session.add(Stock(
                    symbol=s["symbol"],
                    company=s["company"],
                    sector=s.get("sector"),
                    sub_sector=s.get("sub_sector"),
                    country=s.get("country"),
                    price=s.get("price", 0),
                    quantity=s.get("quantity", 0),
                    asset_class=s.get("asset_class", "equity"),
                    expense_ratio=s.get("expense_ratio"),
                    yield_pct=s.get("yield_pct"),
                    duration=s.get("duration"),
                    category=s.get("category"),
                ))
                stats["stocks"] += 1

    db.session.flush()

    market_file = DATA_DIR / "market_data.json"
    if market_file.exists():
        records = json.loads(market_file.read_text())
        for r in records:
            dt = datetime.fromisoformat(r["datetime"])
            if not MarketData.query.filter_by(instrument=r["instrument"], datetime=dt).first():
                db.session.add(MarketData(
                    instrument=r["instrument"],
                    datetime=dt,
                    open=r["open"],
                    high=r["high"],
                    low=r["low"],
                    close=r["close"],
                    volume=r["volume"],
                    vwap=r.get("vwap"),
                    amount=r.get("amount"),
                    factor=r.get("factor", 1.0),
                    turnover=r.get("turnover"),
                    float_shares=r.get("float_shares"),
                ))
                stats["market_data"] += 1

    users_file = DATA_DIR / "users.json"
    if users_file.exists():
        users = json.loads(users_file.read_text())
        for u in users:
            if not User.query.filter_by(email=u["email"]).first():
                user = User(
                    username=u["username"],
                    email=u["email"],
                    risk_averse=u.get("risk_averse", "no"),
                )
                user.set_password(u["password"])
                db.session.add(user)
                db.session.flush()
                db.session.add(Account(
                    user_id=user.user_id,
                    balance=u.get("balance", 10000.00),
                ))
                stats["users"] += 1

    db.session.commit()
    msg = f"Seed complete: {stats['stocks']} stocks, {stats['market_data']} market data records, {stats['users']} users"
    print(msg)
    return msg
