import math
import statistics

from sqlalchemy import select, func
from .extensions import db
from decimal import Decimal
from .models import User, Stock, Score, Log, Transaction, Account, Holding, MarketData
from datetime import datetime, timezone, timedelta, date
from collections import defaultdict

# USERS
def upsert_user(username: str, email: str, password_plain: str, risk_averse='no') -> User:
    user = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None:
        user = User(username=username, email=email, risk_averse=risk_averse)
        user.set_password(password_plain)
        db.session.add(user)
    else:
        user.username = username
        user.risk_averse = risk_averse
        user.set_password(password_plain)
    return user

# STOCKS
def upsert_stock(symbol: str, company: str, sector=None, sub_sector=None, country=None,
                 price=0.0, quantity=0, asset_class='equity', expense_ratio=None,
                 yield_pct=None, duration=None, category=None) -> Stock:
    stock = db.session.execute(select(Stock).where(Stock.symbol == symbol)).scalar_one_or_none()
    if stock is None:
        stock = Stock(symbol=symbol, company=company, sector=sector, sub_sector=sub_sector,
                      country=country, price=price, quantity=quantity,
                      asset_class=asset_class, expense_ratio=expense_ratio,
                      yield_pct=yield_pct, duration=duration, category=category)
        db.session.add(stock)
    else:
        stock.company = company
        stock.sector = sector
        stock.sub_sector = sub_sector
        stock.country = country
        stock.price = price
        stock.quantity = quantity
        stock.asset_class = asset_class
        stock.expense_ratio = expense_ratio
        stock.yield_pct = yield_pct
        stock.duration = duration
        stock.category = category
    return stock

# SCORES
def add_score_for_symbol(symbol: str, price=None, quantity=None, volatility=None, growth=None) -> Score:
    stock = db.session.execute(select(Stock).where(Stock.symbol == symbol)).scalar_one()
    score = Score(stock_id=stock.stock_id, price=price, quantity=quantity, volatility=volatility, growth=growth)
    db.session.add(score)
    return score

# LOGS
def add_log_for_email(email: str, action_type: str, details=None) -> Log:
    user = db.session.execute(select(User).where(User.email == email)).scalar_one()
    log = Log(user_id=user.user_id, action_type=action_type, details=details)
    db.session.add(log)
    return log

# TRANSACTIONS
def add_transaction(email: str, symbol: str, txn_type: str, qty: int, price: float) -> Transaction:
    user = db.session.execute(select(User).where(User.email == email)).scalar_one()
    stock = db.session.execute(select(Stock).where(Stock.symbol == symbol)).scalar_one()
    txn = Transaction(user_id=user.user_id, stock_id=stock.stock_id, transaction_type=txn_type,
                      quantity_transac=qty, price_transac=price)
    db.session.add(txn)
    return txn


def process_transaction(user_id: int, stock_id: int, txn_type: str, qty: int) -> Transaction:
    """
    Process a complete transaction: validate, update account, update holdings, and record transaction.
    Uses current stock price from MongoDB.
    
    Args:
        user_id: ID of the user making the transaction
        stock_id: ID of the stock being traded (MySQL stock_id)
        txn_type: 'buy' or 'sell'
        qty: Quantity of shares
    
    Returns:
        Transaction object
    
    Raises:
        ValueError: If validation fails (insufficient funds/holdings/stock not found)
    """
    stock = db.session.get(Stock, stock_id)
    if not stock:
        raise ValueError(f"Stock with ID {stock_id} not found")
    
    if not stock.price or stock.price <= 0:
        raise ValueError(f"Stock {stock.symbol} does not have a valid price")
    
    price = Decimal(str(stock.price))
    total_cost = price * Decimal(qty)
    
    # Get or create account
    account = db.session.execute(
        select(Account).where(Account.user_id == user_id)
    ).scalar_one_or_none()
    
    if not account:
        raise ValueError("Account not found. Please create an account first.")
    
    # Ensure balance is Decimal (handle legacy float values)
    if not isinstance(account.balance, Decimal):
        account.balance = Decimal(str(account.balance))
    
    # Validate and update based on transaction type
    if txn_type == 'buy':
        # Check if user has enough balance
        if account.balance < total_cost:
            raise ValueError(f"Insufficient funds. Balance: {account.balance}, Required: {total_cost}")
        
        # Deduct from account balance
        account.balance -= total_cost
        
        # Update or create holding
        holding = db.session.execute(
            select(Holding).where(
                Holding.user_id == user_id,
                Holding.stock_id == stock_id
            )
        ).scalar_one_or_none()
        
        if holding:
            holding.quantity += qty
        else:
            holding = Holding(user_id=user_id, stock_id=stock_id, quantity=qty)
            db.session.add(holding)
    
    elif txn_type == 'sell':
        # Check if user has enough holdings
        holding = db.session.execute(
            select(Holding).where(
                Holding.user_id == user_id,
                Holding.stock_id == stock_id
            )
        ).scalar_one_or_none()
        
        if not holding or holding.quantity < qty:
            current_qty = holding.quantity if holding else 0
            raise ValueError(f"Insufficient holdings. You have {current_qty} shares, trying to sell {qty}")
        
        # Update holding quantity
        holding.quantity -= qty
        
        # Remove holding if quantity becomes 0
        if holding.quantity == 0:
            db.session.delete(holding)
        
        # Add to account balance
        account.balance += total_cost
    
    else:
        raise ValueError(f"Invalid transaction type: {txn_type}. Must be 'buy' or 'sell'")
    
    # Create transaction record
    txn = Transaction(
        user_id=user_id,
        stock_id=stock_id,
        transaction_type=txn_type,
        quantity_transac=qty,
        price_transac=price
    )
    db.session.add(txn)
    
    return txn

# SEARCH STOCKS
def search_stocks(text: str, country=None, min_price: float = 0, max_price: float = 0,
                  sector=None, sub_sector=None, asset_class=None) -> list[Stock]:
    """
    Search stocks based on text and optional filters.
    Returns first 10 matching results.

    Args:
        text: Search text for symbol or company name
        country: Single country string, comma-separated string, list of countries, or None
        min_price: Minimum price filter
        max_price: Maximum price filter
        sector: Single sector string, comma-separated string, list of sectors, or None
        sub_sector: Single sub_sector string, comma-separated string, list of sub_sectors, or None
        asset_class: Single class string, comma-separated string, list of classes, or None
                     (values match the pipeline AssetClass enum: equity, etf, bond, reit, commodity, crypto)
    """
    
    # Helper function to normalize filter values (handles comma-separated strings)
    def normalize_filter(value):
        if value is None:
            return None
        if isinstance(value, list):
            return [v.strip() for v in value if v.strip()] if value else None
        if isinstance(value, str) and value:
            # Split comma-separated string into list
            parts = [v.strip() for v in value.split(',') if v.strip()]
            return parts if parts else None
        return None
    
    # Normalize all filter values
    country_list = normalize_filter(country)
    sector_list = normalize_filter(sector)
    sub_sector_list = normalize_filter(sub_sector)
    asset_class_list = normalize_filter(asset_class)
    
    query = select(Stock)
    
    # Search text 
    if text:
        search_pattern = f"%{text}%"
        starts_pattern = f"{text}%"
        query = query.where(
            db.or_(
                Stock.symbol.ilike(search_pattern),
                Stock.company.ilike(search_pattern)
            )
        ).order_by(
            # Prioritize: symbol starts with > company starts with > others
            db.case(
                (Stock.symbol.ilike(starts_pattern), 1),
                (Stock.company.ilike(starts_pattern), 2),
                else_=3
            ),
            Stock.symbol  # Then alphabetically
        )
    
    # Apply country filter
    if country_list:
        query = query.where(Stock.country.in_(country_list))
    
    # Apply price range filter if both min and max are not 0
    if min_price > 0 or max_price > 0:
        if min_price > 0:
            query = query.where(Stock.price >= min_price)
        if max_price > 0:
            query = query.where(Stock.price <= max_price)
    
    # Apply sector filter
    if sector_list:
        query = query.where(Stock.sector.in_(sector_list))
    
    # Apply sub_sector filter
    if sub_sector_list:
        query = query.where(Stock.sub_sector.in_(sub_sector_list))

    # Apply asset_class filter
    if asset_class_list:
        query = query.where(Stock.asset_class.in_([c.lower() for c in asset_class_list]))
    
    # Limit to 50 results
    query = query.limit(50)
    
    results = db.session.execute(query).scalars().all()
    return results


RISK_LEVELS = ("conservative", "balanced", "aggressive")
TIME_HORIZONS = ("short", "medium", "long")

# Slot weights per (risk, horizon) for /recommendations. Classes absent from
# a profile are never recommended for it. SHORT horizons favor fast movers
# (equity/crypto/commodity) — bonds and broad funds need time to pay off;
# LONG horizons favor compounding diversified holdings. Risk counterbalances:
# conservative never holds crypto or commodities in any horizon.
PROFILE_MATRIX = {
    ("conservative", "short"):  {"etf": 4, "bond": 3, "equity": 2, "reit": 1},
    ("conservative", "medium"): {"bond": 4, "etf": 3, "reit": 2, "equity": 1},
    ("conservative", "long"):   {"etf": 4, "bond": 2, "equity": 2, "reit": 2},
    ("balanced", "short"):      {"equity": 4, "etf": 2, "commodity": 2, "reit": 1, "bond": 1},
    ("balanced", "medium"):     {"equity": 3, "etf": 3, "bond": 2, "reit": 1, "commodity": 1},
    ("balanced", "long"):       {"etf": 4, "equity": 3, "bond": 1, "reit": 1, "commodity": 1},
    ("aggressive", "short"):    {"equity": 4, "crypto": 3, "commodity": 2, "reit": 1},
    ("aggressive", "medium"):   {"equity": 5, "crypto": 2, "commodity": 1, "reit": 1, "etf": 1},
    ("aggressive", "long"):     {"equity": 4, "etf": 2, "crypto": 2, "reit": 1, "commodity": 1},
}

# How well each asset class fits a time horizon, 0-1. Short favors fast
# movers: only volatile growth assets can produce meaningful gains before a
# near-term exit; the risk-fit term counterbalances for cautious investors.
HORIZON_FIT = {
    "short":  {"crypto": 1.0, "commodity": 0.9, "equity": 0.8, "etf": 0.5, "reit": 0.4, "bond": 0.2},
    "medium": {"etf": 0.9, "equity": 0.8, "bond": 0.7, "reit": 0.7, "commodity": 0.5, "crypto": 0.5},
    "long":   {"etf": 1.0, "equity": 0.9, "reit": 0.8, "bond": 0.6, "commodity": 0.4, "crypto": 0.4},
}

# Preferred bond duration (years) per horizon — a bond maturing near the exit
# date fits better than one maturing far past it.
BOND_TARGET_DURATION = {"short": 2.0, "medium": 7.0, "long": 15.0}

# Annualized volatility assumed when an instrument has too little price
# history to measure it.
ASSET_CLASS_VOL_FALLBACK = {"bond": 0.06, "etf": 0.15, "reit": 0.20,
                            "commodity": 0.22, "equity": 0.25, "crypto": 0.70}
VOL_WINDOW_DAYS = 90
MIN_CLOSES_FOR_VOL = 30
TRADING_DAYS_PER_YEAR = 252


def _allocate_slots(weights: dict, limit: int) -> dict:
    """Split `limit` slots across classes proportionally to weights,
    assigning remainder slots to the largest fractional shares."""
    total = sum(weights.values())
    raw = {cls: limit * weight / total for cls, weight in weights.items()}
    allocation = {cls: int(share) for cls, share in raw.items()}
    remainder = limit - sum(allocation.values())
    by_fraction = sorted(raw.items(), key=lambda kv: kv[1] - int(kv[1]), reverse=True)
    for cls, _ in by_fraction[:remainder]:
        allocation[cls] += 1
    return allocation


def _latest_score_map(model_name):
    """stock_id -> latest score, optionally restricted to one model."""
    latest_subq = select(Score.stock_id, func.max(Score.score_id).label("max_id"))
    if model_name:
        latest_subq = latest_subq.where(Score.model_name == model_name)
    latest_subq = latest_subq.group_by(Score.stock_id).subquery()
    rows = db.session.execute(
        select(Score.stock_id, Score.growth)
        .join(latest_subq, Score.score_id == latest_subq.c.max_id)
    ).all()
    return {stock_id: float(growth) for stock_id, growth in rows if growth is not None}


def _annualized_volatility_map(symbols, window=VOL_WINDOW_DAYS,
                               min_closes=MIN_CLOSES_FOR_VOL):
    """symbol -> annualized stdev of daily returns over the last `window` closes.

    Symbols with fewer than `min_closes` usable closes are omitted; callers
    apply ASSET_CLASS_VOL_FALLBACK for those. Computed per request rather
    than persisted to Score.volatility — the whole universe is a few
    thousand rows on an indexed query; persist from run_daily_job if the
    universe ever grows enough to make this slow.
    """
    if not symbols:
        return {}
    rows = db.session.execute(
        select(MarketData.instrument, MarketData.close)
        .where(MarketData.instrument.in_(list(symbols)))
        .order_by(MarketData.instrument, MarketData.datetime.desc())
    ).all()

    closes_by_symbol = defaultdict(list)
    for symbol, close in rows:
        closes = closes_by_symbol[symbol]
        if len(closes) <= window and close is not None and float(close) > 0:
            closes.append(float(close))

    vol_map = {}
    for symbol, closes in closes_by_symbol.items():
        if len(closes) < min_closes:
            continue
        returns = [closes[i] / closes[i + 1] - 1 for i in range(len(closes) - 1)]
        vol_map[symbol] = statistics.pstdev(returns) * math.sqrt(TRADING_DAYS_PER_YEAR)
    return vol_map


def _min_max_normalize(values: dict) -> dict:
    """Scale values to [0, 1]; degenerate inputs (all equal) map to 0.5."""
    if not values:
        return {}
    lo, hi = min(values.values()), max(values.values())
    if hi == lo:
        return {key: 0.5 for key in values}
    return {key: (val - lo) / (hi - lo) for key, val in values.items()}


def _percentile_ranks(values: dict) -> dict:
    """Percentile rank in [0, 1] per key; ties get midrank, degenerate -> 0.5."""
    if not values:
        return {}
    n = len(values)
    if n == 1:
        return {key: 0.5 for key in values}
    ordered = sorted(values.values())
    ranks = {}
    for key, val in values.items():
        below = sum(1 for v in ordered if v < val)
        equal = sum(1 for v in ordered if v == val)
        ranks[key] = (below + 0.5 * (equal - 1)) / (n - 1)
    return ranks


def _horizon_fit(stock, horizon: str) -> float:
    """0-1 fit of an instrument for a time horizon (class-based; bonds also
    compare their duration to the horizon's target)."""
    base = HORIZON_FIT[horizon].get(stock.asset_class or "equity", 0.5)
    if stock.asset_class == "bond" and stock.duration is not None:
        target = BOND_TARGET_DURATION[horizon]
        base *= 1.0 - min(abs(float(stock.duration) - target), 10.0) / 20.0
    return base


def _risk_fit(risk: str, risk_score: float) -> float:
    """How well a normalized riskiness (0-1) suits a risk tolerance."""
    if risk == "conservative":
        return 1.0 - risk_score
    if risk == "aggressive":
        return risk_score
    return 1.0 - abs(risk_score - 0.5)


def get_recommendations(risk: str, horizon: str = "medium", limit: int = 10):
    """
    Top instruments across all asset classes for a risk profile and time
    horizon, the two weighted equally.

    Each class in the (risk, horizon) profile gets a share of `limit` slots;
    within a class, instruments are ranked by a composite of three equal-weight
    components, each normalized to [0, 1] over the request universe:
    ML return score (percentile rank of the latest ensemble prediction, 0.5
    when unscored), risk fit (realized annualized volatility vs the investor's
    tolerance), and horizon fit (asset class vs the exit timeline). Slots a
    thin class can't fill go to the best remaining instruments of the other
    profile classes, so the result never includes a class outside the profile.

    Returns [(Stock, ml_score_or_None, composite), ...] ordered by composite
    descending.
    """
    weights = PROFILE_MATRIX[(risk, horizon)]
    allocation = _allocate_slots(weights, limit)

    score_map = _latest_score_map("ensemble")
    if not score_map:
        # Scores written before multi-model support have no ensemble rows
        score_map = _latest_score_map(None)

    stocks = db.session.execute(
        select(Stock).where(Stock.asset_class.in_(list(weights)))
    ).scalars().all()
    by_class = defaultdict(list)
    for stock in stocks:
        by_class[stock.asset_class].append(stock)

    return_scores = _percentile_ranks(
        {s.stock_id: score_map[s.stock_id] for s in stocks if s.stock_id in score_map}
    )
    vol_by_symbol = _annualized_volatility_map([s.symbol for s in stocks])
    risk_scores = _min_max_normalize({
        s.stock_id: vol_by_symbol.get(
            s.symbol, ASSET_CLASS_VOL_FALLBACK.get(s.asset_class, 0.25))
        for s in stocks
    })

    composite = {
        s.stock_id: (
            return_scores.get(s.stock_id, 0.5)
            + _risk_fit(risk, risk_scores[s.stock_id])
            + _horizon_fit(s, horizon)
        ) / 3.0
        for s in stocks
    }

    def rank_key(stock):
        return (-composite[stock.stock_id],
                score_map.get(stock.stock_id) is None,
                -float(stock.price or 0))

    picked, leftovers = [], []
    for cls, slots in allocation.items():
        ranked = sorted(by_class.get(cls, []), key=rank_key)
        picked.extend(ranked[:slots])
        leftovers.extend(ranked[slots:])

    if len(picked) < limit:
        leftovers.sort(key=rank_key)
        picked.extend(leftovers[: limit - len(picked)])

    picked.sort(key=rank_key)
    return [(stock, score_map.get(stock.stock_id), composite[stock.stock_id])
            for stock in picked]


def run_daily_job():
    """
    Daily job (cron): incremental market-data refresh for every instrument
    in the DB, via the ingestion pipeline, plus Stock.price refresh.
    """
    from sqlalchemy import select as sa_select
    from flask import current_app
    from .ingestion import run_update, app_db_path
    from .routes import _asset_class_map

    now_utc = datetime.now(timezone.utc).isoformat()
    print(f"[CRON] Daily job started at {now_utc}")

    symbols = db.session.execute(sa_select(Stock.symbol)).scalars().all()
    report = run_update(
        sorted(symbols),
        db_path=app_db_path(current_app.config['SQLALCHEMY_DATABASE_URI']),
        refresh_prices=True,
        asset_class_map=_asset_class_map(),
    )
    db.session.expire_all()

    print("[CRON] Daily job finished")
    return {"timestamp": now_utc, "market_data": report.to_dict()}
  
def calculate_portfolio_history(user_id: int):
    """
    Calculate daily portfolio value from first transaction to today.
    
    Args:
        user_id: ID of the user
    
    Returns:
        List of dicts with 'date' and 'value' keys, or empty list if no transactions
    """
    # Get all user transactions ordered by date
    transactions = db.session.execute(
        select(Transaction)
        .where(Transaction.user_id == user_id)
        .order_by(Transaction.date_transac)
    ).scalars().all()
    
    if not transactions:
        return []
    
    # Get date range
    start_date = transactions[0].date_transac.date()
    end_date = date.today()
    
    stock_ids = set(t.stock_id for t in transactions)
    stock_map = {}

    for sid in stock_ids:
        stock = db.session.get(Stock, sid)
        if stock:
            stock_map[sid] = stock

    price_map = {}

    for sid, stock in stock_map.items():
        symbol = stock.symbol
        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(end_date, datetime.max.time())

        market_data_records = db.session.execute(
            select(MarketData.datetime, MarketData.close)
            .where(
                MarketData.instrument == symbol,
                MarketData.datetime >= start_dt,
                MarketData.datetime <= end_dt
            )
        ).all()

        for record in market_data_records:
            record_date = record.datetime.date().isoformat()
            price_map[(symbol, record_date)] = float(record.close)
    
    # Calculate portfolio value for each date
    result = []
    current_holdings = defaultdict(int)  # {stock_id: shares}
    transaction_index = 0
    
    # Iterate through each date
    current_date = start_date
    while current_date <= end_date:
        date_str = current_date.isoformat()
        
        # Process all transactions on this date
        while transaction_index < len(transactions):
            txn = transactions[transaction_index]
            txn_date = txn.date_transac.date()
            
            if txn_date > current_date:
                break
            
            if txn_date == current_date:
                # Update holdings based on transaction type
                if txn.transaction_type.lower() == 'buy':
                    current_holdings[txn.stock_id] += txn.quantity_transac
                elif txn.transaction_type.lower() == 'sell':
                    current_holdings[txn.stock_id] -= txn.quantity_transac
                
                transaction_index += 1
            else:
                transaction_index += 1
        
        # Calculate portfolio value for this date
        portfolio_value = 0.0
        
        for stock_id, shares in current_holdings.items():
            if shares <= 0:
                continue
            
            stock = stock_map.get(stock_id)
            if not stock:
                continue
            
            symbol = stock.symbol
            
            # Try to get price for this date, fallback to previous dates
            price = None
            check_date = current_date
            max_lookback = 7  # Look back up to 7 days for weekends/holidays
            
            for _ in range(max_lookback):
                check_date_str = check_date.isoformat()
                price = price_map.get((symbol, check_date_str))
                if price:
                    break
                check_date -= timedelta(days=1)
            
            # If still no price, use current stock price as fallback
            if not price and stock.price:
                price = float(stock.price)
            
            if price:
                portfolio_value += shares * price
        
        # Add to result
        result.append({
            'date': date_str,
            'value': round(portfolio_value, 2)
        })
        
        # Move to next date
        current_date += timedelta(days=1)
    
    return result
