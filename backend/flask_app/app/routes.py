from flask import Blueprint, request, jsonify, current_app
from sqlalchemy import select, func
from . import db, jwt
from .models import User, Stock, Account, Holding, Transaction, Score, MarketData, Watchlist
from flask_jwt_extended import create_access_token, create_refresh_token, jwt_required, get_jwt_identity
from .services import upsert_user, upsert_stock, add_transaction, search_stocks, process_transaction, calculate_portfolio_history, get_recommendations, RISK_LEVELS, TIME_HORIZONS
from .ingestion import run_ingestion, run_update, AssetClass, app_db_path
from .seed import seed_database
import yfinance as yf
from dataclasses import replace
from datetime import datetime, timezone
import os


routes_bp = Blueprint('routes', __name__)

from .services import run_daily_job

cron_bp = Blueprint("cron", __name__)  # separate blueprint for cron routes

CRON_SECRET = os.getenv("CRON_SECRET")  # set in Vercel dashboard

@routes_bp.route('/signup', methods=['POST'])
def signup():
    data = request.get_json()
    if User.query.filter_by(email=data['email']).first():
        return jsonify({'error': 'Email already registered'}), 400
    
    user = User(username=data['username'], email=data['email'])
    user.set_password(data['password'])
    db.session.add(user)
    db.session.flush()  # Get user_id before creating account
    
    # Auto-create account with default balance
    from decimal import Decimal
    account = Account(user_id=user.user_id, balance=Decimal('10000.00'))
    db.session.add(account)
    db.session.commit()
    
    return jsonify({'message': 'User created successfully'}), 201

@routes_bp.route('/login', methods=['POST'])
def login():
    data = request.get_json()
    username_or_email = data.get('username')
    
    # Query for user by username OR email
    user = User.query.filter(
        db.or_(User.username == username_or_email, User.email == username_or_email)
    ).first()
    
    if user and user.check_password(data['password']):
        identity = str(user.user_id)
        access_token = create_access_token(identity=identity)
        refresh_token = create_refresh_token(identity=identity)

        # Get account balance
        account = Account.query.filter_by(user_id=user.user_id).first()

        # Calculate total holdings value
        holdings = Holding.query.filter(Holding.user_id == user.user_id).all()
        total_holdings_value = 0.0

        for holding in holdings:
            stock = db.session.get(Stock, holding.stock_id)
            if stock and stock.price:
                total_holdings_value += float(stock.price) * holding.quantity

        return jsonify({
            'token': access_token,
            'refresh_token': refresh_token,
            'user': {
                'user_id': user.user_id,
                'username': user.username,
                'email': user.email,
                'balance': float(account.balance) if account else 0.00,
                'holdings_value': total_holdings_value
            }
        }), 200
    return jsonify({'error': 'Invalid credentials'}), 401


@routes_bp.route('/refresh', methods=['POST'])
@jwt_required(refresh=True)
def refresh():
    identity = get_jwt_identity()
    access_token = create_access_token(identity=identity)
    return jsonify({'token': access_token}), 200


@routes_bp.route('/score', methods=['POST'])
def score():
    """
    Run the ML scoring workflow and save predictions to the Score table.

    Runs one workflow per asset class (Alpha158 features are normalized
    cross-sectionally, so bonds must not be ranked against equities); each
    class gets its own train/valid/test split and ensemble. Passing explicit
    symbols via {"config": {"symbols": [...]}} skips the per-class split and
    scores that universe in a single run.
    """
    try:
        from .scoring import QlibConfig, load_config_from_env, run_scoring_workflow
    except ImportError:
        return jsonify({'error': 'Scoring module not available (pyqlib not installed)'}), 501

    payload = request.get_json(silent=True) or {}
    overrides = payload.get('config') if isinstance(payload, dict) else {}
    models = payload.get('models') if isinstance(payload, dict) else None
    config: QlibConfig = load_config_from_env(overrides)

    symbol_map = {
        s.symbol: s for s in db.session.execute(select(Stock)).scalars().all()
    }

    if config.symbols:
        class_universe = {"custom": list(config.symbols)}
    else:
        class_universe = {}
        for s in symbol_map.values():
            class_universe.setdefault(s.asset_class or "equity", []).append(s.symbol)

    def _save_scores(results, model_name, train_start, train_end):
        # Keep only the most recent score per symbol
        latest_by_symbol: dict = {}
        for r in results:
            sym = r["symbol"]
            if sym not in latest_by_symbol or r["timestamp"] > latest_by_symbol[sym]["timestamp"]:
                latest_by_symbol[sym] = r
        count = 0
        for sym, r in latest_by_symbol.items():
            stock = symbol_map.get(sym)
            if not stock or r["score"] != r["score"]:  # skip unknown symbols and NaN scores
                continue
            db.session.add(Score(
                stock_id=stock.stock_id,
                price=float(stock.price or 0),
                quantity=stock.quantity,
                growth=r["score"],
                model_name=model_name,
                train_start=train_start,
                train_end=train_end,
            ))
            count += 1
        return count

    class_reports = {}
    class_errors = {}
    saved = 0
    for asset_class, symbols in sorted(class_universe.items()):
        cls_config = replace(config, symbols=sorted(symbols))
        try:
            response = run_scoring_workflow(cls_config, models=models)
        except Exception as exc:
            current_app.logger.exception("Scoring workflow failed for asset class %s", asset_class)
            class_errors[asset_class] = str(exc) or exc.__class__.__name__
            continue

        for name, report in response["models"].items():
            if report.get("status") == "ok":
                current_app.logger.info(
                    "[%s] model %s validation metrics: %s",
                    asset_class, name, report["validation"])
            else:
                current_app.logger.warning(
                    "[%s] model %s %s: %s",
                    asset_class, name, report["status"], report.get("reason"))

        train_start_str, train_end_str = response["segments"]["train"]
        train_start = datetime.strptime(train_start_str, "%Y-%m-%d").date()
        train_end = datetime.strptime(train_end_str, "%Y-%m-%d").date()

        for name, report in response["models"].items():
            if report.get("status") == "ok":
                saved += _save_scores(report["results"], name, train_start, train_end)
        saved += _save_scores(response["ensemble"]["results"], "ensemble",
                              train_start, train_end)
        class_reports[asset_class] = response

    if not class_reports:
        return jsonify({
            'error': 'Scoring failed for every asset class',
            'details': class_errors,
        }), 500

    db.session.commit()
    return jsonify({
        'asset_classes': class_reports,
        'errors': class_errors,
        'saved_to_db': saved,
    }), 200


@routes_bp.route('/users', methods=['POST'])
def create_or_update_user():
    data = request.get_json()
    u = upsert_user(
        username=data["username"],
        email=data["email"],
        password_plain=data["password"],
        risk_averse=data.get("risk_averse", "no"),
    )
    db.session.commit()
    return jsonify({"user_id": u.user_id}), 201

@routes_bp.route('/stocks', methods=['POST'])
def create_or_update_stock():
    data = request.get_json()
    s = upsert_stock(
        symbol=data["symbol"],
        company=data["company"],
        sector=data.get("sector"),
        sub_sector=data.get("sub_sector"),
        country=data.get("country"),
        price=data.get("price", 0.0),
        quantity=data.get("quantity", 0),
        asset_class=data.get("asset_class", "equity"),
        expense_ratio=data.get("expense_ratio"),
        yield_pct=data.get("yield_pct"),
        duration=data.get("duration"),
        category=data.get("category"),
    )
    db.session.commit()
    return jsonify({"stock_id": s.stock_id}), 201

@routes_bp.route('/transactions', methods=['POST'])
def create_transaction():
    data = request.get_json()
    t = add_transaction(
        email=data["email"],
        symbol=data["symbol"],
        txn_type=data["transaction_type"],
        qty=int(data["quantity"]),
        price=float(data["price"]),
    )
    db.session.commit()
    return jsonify({"transaction_id": t.transaction_id}), 201


@routes_bp.route('/transactions/execute', methods=['POST'])
@jwt_required()
def execute_transaction():
    """
    Execute a complete transaction (buy/sell) for the authenticated user.
    Updates account balance and holdings automatically.
    Price is automatically fetched from the stock's current price.
    
    Request body:
    {
        "stock_id": 1,
        "transaction_type": "buy" or "sell",
        "quantity": 10
    }
    """
    user_id = get_jwt_identity()
    data = request.get_json()
    
    try:
        stock_id = data.get("stock_id")
        txn_type = data.get("transaction_type")
        qty = int(data.get("quantity", 0))
        
        if not stock_id or not txn_type:
            return jsonify({'error': 'stock_id and transaction_type are required'}), 400
        
        if qty <= 0:
            return jsonify({'error': 'quantity must be greater than 0'}), 400
        
        # Process the transaction (price is fetched from stock table)
        transaction = process_transaction(
            user_id=int(user_id),
            stock_id=stock_id,
            txn_type=txn_type,
            qty=qty
        )
        db.session.commit()
        
        # Get updated account balance
        account = Account.query.filter_by(user_id=user_id).first()
        
        return jsonify({
            'message': f'Transaction executed successfully',
            'transaction_id': transaction.transaction_id,
            'transaction_type': transaction.transaction_type,
            'quantity': transaction.quantity_transac,
            'price': float(transaction.price_transac),
            'total': float(transaction.price_transac * transaction.quantity_transac),
            'new_balance': float(account.balance) if account else None
        }), 201
        
    except ValueError as e:
        db.session.rollback()
        print(f"ValueError: {str(e)}")
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        db.session.rollback()
        import traceback
        print(f"Exception: {str(e)}")
        traceback.print_exc()
        return jsonify({'error': f'Transaction failed: {str(e)}'}), 500



@routes_bp.route('/transactions', methods=['GET'])
@jwt_required()
def get_user_transactions():
    """Get all transactions for the authenticated user, sorted by date (newest first)"""
    user_id = get_jwt_identity()
    
    # Query transactions from MySQL
    transactions = Transaction.query\
        .filter(Transaction.user_id == user_id)\
        .order_by(Transaction.date_transac.desc())\
        .all()
    
    transactions_data = []
    for transaction in transactions:
        stock = db.session.get(Stock, transaction.stock_id)

        transactions_data.append({
            'transaction_id': transaction.transaction_id,
            'user_id': transaction.user_id,
            'stock_id': transaction.stock_id,
            'stock_symbol': stock.symbol if stock else None,
            'stock_company': stock.company if stock else None,
            'transaction_type': transaction.transaction_type,
            'quantity': transaction.quantity_transac,
            'price': float(transaction.price_transac),
            'date': transaction.date_transac.isoformat() if transaction.date_transac else None
        })

    return jsonify(transactions_data), 200


@routes_bp.route('/transactions/<int:transaction_id>', methods=['GET'])
@jwt_required()
def get_transaction(transaction_id):
    """Get a specific transaction for the authenticated user"""
    user_id = get_jwt_identity()

    transaction = Transaction.query.filter_by(
        transaction_id=transaction_id,
        user_id=user_id
    ).first()

    if not transaction:
        return jsonify({'error': 'Transaction not found'}), 404

    stock = db.session.get(Stock, transaction.stock_id)

    return jsonify({
        'transaction_id': transaction.transaction_id,
        'user_id': transaction.user_id,
        'stock_id': transaction.stock_id,
        'stock_symbol': stock.symbol if stock else None,
        'stock_company': stock.company if stock else None,
        'transaction_type': transaction.transaction_type,
        'quantity': transaction.quantity_transac,
        'price': float(transaction.price_transac),
        'date': transaction.date_transac.isoformat() if transaction.date_transac else None
    }), 200
    
@routes_bp.route('/seed_database', methods=['POST'])
def seed_database_endpoint():
    result = seed_database()
    return result, 201

@routes_bp.route('/popular', methods=['GET'])
def popular_stocks():
    """
    Return the top popular stocks ranked by turnover (price_transac * quantity_transac).
    Falls back to highest-priced stocks when no turnover data exists.
    Optional ?asset_class= filter (comma-separated, e.g. "etf" or "reit,commodity,crypto").
    """
    try:
        limit = int(request.args.get("limit", 6))
    except ValueError:
        limit = 6
    limit = max(0, limit)
    if limit == 0:
        return jsonify([]), 200

    asset_classes = _parse_asset_class_arg()

    turnover_expr = func.sum(Transaction.price_transac * Transaction.quantity_transac)
    popular_query = (
        select(Stock, turnover_expr.label("turnover"))
        .join(Transaction, Stock.stock_id == Transaction.stock_id)
        .group_by(Stock.stock_id)
        .order_by(turnover_expr.desc())
        .limit(limit)
    )
    if asset_classes:
        popular_query = popular_query.where(Stock.asset_class.in_(asset_classes))

    rows = db.session.execute(popular_query).all()
    change_map = _get_day_change_map([s.symbol for s, _ in rows])
    response = []
    for stock, turnover in rows:
        entry = _stock_to_response(stock, change_map)
        entry['turnover'] = float(turnover or 0)
        response.append(entry)

    # Fallback: if no turnover data, return highest-priced stocks
    if not response:
        fallback_query = select(Stock).order_by(Stock.price.desc()).limit(limit)
        if asset_classes:
            fallback_query = fallback_query.where(Stock.asset_class.in_(asset_classes))
        fallback = db.session.execute(fallback_query).scalars().all()
        change_map = _get_day_change_map([s.symbol for s in fallback])
        for stock in fallback:
            entry = _stock_to_response(stock, change_map)
            entry['turnover'] = 0.0
            response.append(entry)

    return jsonify(response), 200

@routes_bp.route('/search', methods=['POST'])
def search_stocks_endpoint():
    """
    Search stocks based on text and optional filters.
    Request body:
    {
        "text": "",
        "filters": {
            "country": "" or ["USA", "Canada"],
            "min_price": 0,
            "max_price": 100,
            "sector": "" or ["Technology", "Healthcare"],
            "sub_sector": "" or ["Software", "Biotechnology"],
            "asset_class": "" or ["equity", "etf", "bond", "reit", "commodity", "crypto"]
        }
    }
    """
    data = request.get_json()
    
    text = data.get('text', '')
    filters = data.get('filters', {})
    
    # These can be either strings or lists
    country = filters.get('country', None)
    min_price = float(filters.get('min_price', 0))
    max_price = float(filters.get('max_price', 0))
    sector = filters.get('sector', None)
    sub_sector = filters.get('sub_sector', None)
    asset_class = filters.get('asset_class', None)

    results = search_stocks(
        text=text,
        country=country,
        min_price=min_price,
        max_price=max_price,
        sector=sector,
        sub_sector=sub_sector,
        asset_class=asset_class
    )
    
    return jsonify(_stocks_to_json(results)), 200

@routes_bp.route('/stockbyscore', methods=['GET'])
def stock_by_score():
    """
    Return top-scored stocks ranked by ML prediction score (descending).

    Ranks by the ensemble score by default; `?model=` selects an individual
    model (e.g. `?model=lgb`). `?asset_class=` (comma-separated) restricts the
    ranking to one or more asset classes — scores are produced per class, so
    this ranks within a class. Falls back to a hardcoded list if no scores
    exist in the DB.
    """
    try:
        limit = int(request.args.get("limit", 10))
    except ValueError:
        limit = 10
    limit = max(1, limit)

    requested_model = request.args.get("model")
    model_name = requested_model or "ensemble"
    asset_classes = _parse_asset_class_arg()

    def _latest_scores(model_filter):
        # Latest score per stock, optionally restricted to one model
        latest_subq = select(
            Score.stock_id, func.max(Score.score_id).label("max_id")
        )
        if model_filter:
            latest_subq = latest_subq.where(Score.model_name == model_filter)
        latest_subq = latest_subq.group_by(Score.stock_id).subquery()
        query = (
            select(Stock, Score.growth)
            .join(Score, Stock.stock_id == Score.stock_id)
            .join(latest_subq, Score.score_id == latest_subq.c.max_id)
            .order_by(Score.growth.desc())
            .limit(limit)
        )
        if asset_classes:
            query = query.where(Stock.asset_class.in_(asset_classes))
        return db.session.execute(query).all()

    scored_stocks = _latest_scores(model_name)
    if not scored_stocks and not requested_model:
        # No ensemble rows yet (e.g. scores written before multi-model
        # support) — fall back to the latest scores from any model.
        scored_stocks = _latest_scores(None)

    if not scored_stocks:
        # Fallback when no scores exist yet: popular equities, or the
        # highest-priced instruments of the requested classes.
        if asset_classes:
            fallback_query = (
                select(Stock)
                .where(Stock.asset_class.in_(asset_classes))
                .order_by(Stock.price.desc())
                .limit(limit)
            )
        else:
            fallback_symbols = ["AAPL", "MSFT", "GOOGL", "AMZN", "META",
                                "NVDA", "TSLA", "NFLX", "JPM", "V"]
            fallback_query = select(Stock).where(
                Stock.symbol.in_(fallback_symbols[:limit])
            )
        stocks = db.session.execute(fallback_query).scalars().all()
        change_map = _get_day_change_map([s.symbol for s in stocks])
        return jsonify([_stock_to_response(s, change_map) for s in stocks]), 200

    change_map = _get_day_change_map([stock.symbol for stock, _ in scored_stocks])

    response = []
    for stock, ml_score in scored_stocks:
        entry = _stock_to_response(stock, change_map)
        entry['ml_score'] = float(ml_score) if ml_score else 0.0
        response.append(entry)

    return jsonify(response), 200


@routes_bp.route('/recommendations', methods=['GET'])
def recommended_investments():
    """
    Top instruments across all asset classes for a risk profile and time
    horizon.

    `?risk=` selects the risk tolerance (conservative/balanced/aggressive,
    default balanced), `?horizon=` the exit timeline (short/medium/long,
    default medium) and `?limit=` the number of results (default 10). Each
    (risk, horizon) profile weights the asset classes differently —
    conservative leans bonds/funds, short horizons lean fast movers — and
    within a class instruments are ranked by a composite of ML return score,
    volatility-based risk fit, and horizon fit.
    """
    risk = (request.args.get("risk") or "balanced").strip().lower()
    if risk not in RISK_LEVELS:
        return jsonify({
            "error": f"Unknown risk profile '{risk}'",
            "options": sorted(RISK_LEVELS),
        }), 400

    horizon = (request.args.get("horizon") or "medium").strip().lower()
    if horizon not in TIME_HORIZONS:
        return jsonify({
            "error": f"Unknown time horizon '{horizon}'",
            "options": sorted(TIME_HORIZONS),
        }), 400

    try:
        limit = int(request.args.get("limit", 10))
    except ValueError:
        limit = 10
    limit = max(1, limit)

    results = get_recommendations(risk, horizon, limit)
    change_map = _get_day_change_map([stock.symbol for stock, _, _ in results])

    response = []
    for stock, ml_score, composite in results:
        entry = _stock_to_response(stock, change_map)
        entry['composite_score'] = round(composite, 4)
        if ml_score is not None:
            entry['ml_score'] = ml_score
        response.append(entry)

    return jsonify(response), 200


def _parse_asset_class_arg():
    """Parse ?asset_class= into a lowercase list (empty list = no filter)."""
    raw = request.args.get("asset_class", "")
    return [c.strip().lower() for c in raw.split(",") if c.strip()]


def _asset_class_map():
    """Symbol -> pipeline AssetClass for every instrument in the DB."""
    rows = db.session.execute(select(Stock.symbol, Stock.asset_class)).all()
    result = {}
    for sym, value in rows:
        try:
            result[sym] = AssetClass(value or "equity")
        except ValueError:
            result[sym] = AssetClass.EQUITY
    return result


def _get_day_change_map(symbols):
    """Day change per symbol from the last two closes in MarketData.

    Returns {symbol: (change_abs, change_pct)}; symbols with fewer than
    two data points are omitted (callers default to 0).
    """
    symbols = [s for s in symbols if s]
    if not symbols:
        return {}
    rows = db.session.execute(
        select(MarketData.instrument, MarketData.close)
        .where(MarketData.instrument.in_(symbols))
        .order_by(MarketData.instrument, MarketData.datetime.desc())
    ).all()
    last_closes = {}
    for instrument, close in rows:
        closes = last_closes.setdefault(instrument, [])
        if len(closes) < 2:
            closes.append(float(close))
    change_map = {}
    for symbol, closes in last_closes.items():
        if len(closes) == 2 and closes[1]:
            change = closes[0] - closes[1]
            change_map[symbol] = (change, change / closes[1] * 100.0)
    return change_map


def _stock_to_response(stock, change_map):
    change_abs, change_pct = change_map.get(stock.symbol, (0.0, 0.0))
    return {
        'stock_id': stock.stock_id,
        'symbol': stock.symbol,
        'company': stock.company,
        'sector': stock.sector,
        'sub_sector': stock.sub_sector,
        'country': stock.country,
        'price': float(stock.price or 0),
        'quantity': stock.quantity,
        'asset_class': stock.asset_class or 'equity',
        'expense_ratio': float(stock.expense_ratio) if stock.expense_ratio is not None else None,
        'yield_pct': float(stock.yield_pct) if stock.yield_pct is not None else None,
        'duration': float(stock.duration) if stock.duration is not None else None,
        'category': stock.category,
        'last_updated': stock.last_updated.isoformat() if stock.last_updated else None,
        'change': change_abs,
        'change_pct': change_pct,
    }

def _stocks_to_json(stocks):
    change_map = _get_day_change_map([s.symbol for s in stocks])
    return [_stock_to_response(stock, change_map) for stock in stocks]

@routes_bp.route('/stocks/<symbol>', methods=['GET'])
def get_stock_by_symbol(symbol):
    """
    Get a single stock from the database by symbol.
    
    GET /stocks/AAPL
    
    Returns:
    {
        "stock_id": 123,
        "symbol": "AAPL",
        "company": "Apple Inc.",
        "sector": "Technology",
        "sub_sector": "Consumer Electronics",
        "country": "USA",
        "price": 150.25,
        "quantity": 15000000000,
        "last_updated": "2025-11-22T10:30:00"
    }
    """
    stock = db.session.execute(
        select(Stock).where(Stock.symbol == symbol.upper())
    ).scalar_one_or_none()
    
    if not stock:
        return jsonify({'error': f'Stock {symbol.upper()} not found'}), 404

    return jsonify({
        'stock_id': stock.stock_id,
        'symbol': stock.symbol,
        'company': stock.company,
        'sector': stock.sector,
        'sub_sector': stock.sub_sector,
        'country': stock.country,
        'price': float(stock.price),
        'quantity': stock.quantity,
        'asset_class': stock.asset_class or 'equity',
        'expense_ratio': float(stock.expense_ratio) if stock.expense_ratio is not None else None,
        'yield_pct': float(stock.yield_pct) if stock.yield_pct is not None else None,
        'duration': float(stock.duration) if stock.duration is not None else None,
        'category': stock.category,
        'last_updated': stock.last_updated.isoformat() if stock.last_updated else None
    }), 200


@routes_bp.route('/stocks/all/symbols', methods=['GET'])
def get_all_stock_symbols():
    """
    Get all stock symbols and company names from the database.
    
    GET /stocks/all/symbols
    
    Returns:
    [
        {"symbol": "AAPL", "company": "Apple Inc."},
        {"symbol": "MSFT", "company": "Microsoft Corporation"},
        ...
    ]
    """
    stocks = db.session.execute(
        select(Stock.symbol, Stock.company).order_by(Stock.symbol)
    ).all()
    
    return jsonify([
        {'symbol': symbol, 'company': company}
        for symbol, company in stocks
    ]), 200

@routes_bp.route('/yahoo/<symbol>', methods=['GET'])
def get_yahoo_finance_data(symbol):
    """
    Fetch real-time stock data from Yahoo Finance.
    
    GET /yahoo/AAPL
    
    Returns:
    {
        "symbol": "AAPL",
        "company": "Apple Inc.",
        "sector": "Technology",
        "industry": "Consumer Electronics",
        "price": 150.25,
        "quantity": 15000000000,
        "country": "United States"
    }
    """
    try:
        ticker = yf.Ticker(symbol.upper())
        info = ticker.info
        
        return jsonify({
            'symbol': symbol.upper(),
            'company': info.get('longName') or info.get('shortName'),
            'sector': info.get('sector'),
            'industry': info.get('industry'),
            'price': info.get('currentPrice') or info.get('regularMarketPrice'),
            'quantity': info.get('sharesOutstanding'),
            'country': info.get('country'),
            'market_cap': info.get('marketCap'),
            'pe_ratio': info.get('trailingPE'),
            'dividend_yield': info.get('dividendYield'),
            'week_52_high': info.get('fiftyTwoWeekHigh'),
            'week_52_low': info.get('fiftyTwoWeekLow')
        }), 200
        
    except Exception as e:
        return jsonify({
            'error': f'Failed to fetch data for {symbol}',
            'details': str(e)
        }), 404

@routes_bp.route('/market-data/<symbol>', methods=['GET'])
def get_market_data(symbol):
    """
    Get the latest market data for a symbol from the database.
    
    GET /market-data/AAPL
    
    Returns:
    {
        "id": 123,
        "datetime": "2025-11-23T16:00:00",
        "instrument": "AAPL",
        "open": 265.88,
        "high": 273.315,
        "low": 265.82,
        "close": 271.49,
        "volume": 59030832,
        "vwap": 269.50,
        "amount": 15900000000.00,
        "factor": 1.0,
        "turnover": 0.004,
        "float_shares": 14776353000
    }
    """
    market_data = db.session.execute(
        select(MarketData)
        .where(MarketData.instrument == symbol.upper())
        .order_by(MarketData.datetime.desc())
        .limit(1)
    ).scalar_one_or_none()
    
    if not market_data:
        return jsonify({'error': f'No market data found for {symbol.upper()}'}), 404
    
    return jsonify({
        'id': market_data.id,
        'datetime': market_data.datetime.isoformat(),
        'instrument': market_data.instrument,
        'open': float(market_data.open),
        'high': float(market_data.high),
        'low': float(market_data.low),
        'close': float(market_data.close),
        'volume': market_data.volume,
        'vwap': float(market_data.vwap) if market_data.vwap else None,
        'amount': float(market_data.amount) if market_data.amount else None,
        'factor': float(market_data.factor) if market_data.factor else None,
        'turnover': float(market_data.turnover) if market_data.turnover else None,
        'float_shares': market_data.float_shares
    }), 200

@routes_bp.route('/market-data/<symbol>/history', methods=['GET'])
def get_market_data_history(symbol):
    rows = db.session.execute(
        select(MarketData.datetime, MarketData.close)
        .where(MarketData.instrument == symbol.upper())
        .order_by(MarketData.datetime.asc())
    ).all()

    if not rows:
        return jsonify({'error': f'No market data found for {symbol.upper()}'}), 404

    return jsonify([
        {'date': dt.isoformat(), 'close': float(close)}
        for dt, close in rows
    ]), 200


@routes_bp.route('/market-data/<symbol>/populate', methods=['POST'])
def populate_market_data(symbol):
    """
    Fetch market data for one symbol through the ingestion pipeline
    (provider failover + QC + SQLite/Qlib writes + stock price refresh).

    POST /market-data/AAPL/populate

    Fetches new bars since the symbol's last ingested date (or a 1-year
    backfill if the symbol has no history yet).
    """
    try:
        report = run_update(
            [symbol.upper()],
            db_path=app_db_path(current_app.config['SQLALCHEMY_DATABASE_URI']),
            refresh_prices=True,
            asset_class_map=_asset_class_map(),
        )
        result = report.to_dict()

        if report.failed:
            return jsonify({
                'error': f'Failed to populate market data for {symbol.upper()}',
                'report': result,
            }), 502

        return jsonify({
            'message': f'Market data for {symbol.upper()} updated',
            'report': result,
        }), 200

    except Exception as e:
        return jsonify({
            'error': f'Failed to populate market data for {symbol}',
            'details': str(e)
        }), 500


@routes_bp.route('/market-data/update', methods=['POST'])
def update_all_market_data():
    """
    Incrementally refresh market data for every instrument in the DB and
    update Stock.price from the latest close. Intended for a daily
    after-close cron; also reachable via POST /cron/daily.
    """
    try:
        symbols = db.session.execute(select(Stock.symbol)).scalars().all()
        if not symbols:
            return jsonify({'error': 'No instruments in the database'}), 404

        report = run_update(
            sorted(symbols),
            db_path=app_db_path(current_app.config['SQLALCHEMY_DATABASE_URI']),
            refresh_prices=True,
            asset_class_map=_asset_class_map(),
        )
        # Prices changed under SQLAlchemy's feet via the pipeline's own
        # connection — drop any cached Stock rows in this session.
        db.session.expire_all()

        result = report.to_dict()
        status_code = 200 if not report.failed else 207
        return jsonify({
            'message': (
                f"Updated {len(report.fetched)} symbols, "
                f"{len(report.up_to_date)} already current, "
                f"{len(report.failed)} failed"
            ),
            'report': result,
        }), status_code

    except Exception as e:
        return jsonify({'error': 'Market data update failed', 'details': str(e)}), 500



# =========================
#  ACCOUNT ROUTES
# =========================

@routes_bp.route('/accounts', methods=['GET'])
@jwt_required()
def get_user_account():
    """Get the account for the authenticated user with total holdings value"""
    user_id = get_jwt_identity()
    account = Account.query.filter_by(user_id=user_id).first()
    
    if not account:
        return jsonify({'error': 'Account not found'}), 404
    
    holdings = Holding.query.filter(Holding.user_id == user_id).all()
    total_holdings_value = 0.0

    for holding in holdings:
        stock = db.session.get(Stock, holding.stock_id)
        if stock and stock.price:
            total_holdings_value += float(stock.price) * holding.quantity

    response = jsonify({
        'user_id': account.user_id,
        'cash_balance': float(account.balance),
        'holdings_value': total_holdings_value,
        'created_at': account.created_at.isoformat() if account.created_at else None,
        'updated_at': account.updated_at.isoformat() if account.updated_at else None
    })
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response, 200


@routes_bp.route('/account/<int:user_id>', methods=['GET'])
@jwt_required()
def get_account_by_user_id(user_id):
    """Get account by user_id (with authorization check)"""
    requesting_user_id = int(get_jwt_identity())

    if requesting_user_id != user_id:
        return jsonify({'error': 'Unauthorized'}), 403

    account = Account.query.filter_by(user_id=user_id).first()

    if not account:
        return jsonify({'error': 'Account not found'}), 404

    holdings = Holding.query.filter(Holding.user_id == user_id).all()
    total_holdings_value = 0.0

    for holding in holdings:
        stock = db.session.get(Stock, holding.stock_id)
        if stock and stock.price:
            total_holdings_value += float(stock.price) * holding.quantity

    response = jsonify({
        'user_id': account.user_id,
        'cash_balance': float(account.balance),
        'holdings_value': total_holdings_value,
        'created_at': account.created_at.isoformat() if account.created_at else None,
        'updated_at': account.updated_at.isoformat() if account.updated_at else None
    })
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response, 200


@routes_bp.route('/portfolio/history/<int:user_id>', methods=['GET'])
@jwt_required()
def get_portfolio_history(user_id):
    """Get historical portfolio values from first transaction to today"""
    requesting_user_id = int(get_jwt_identity())
    
    # Authorization: user can only access their own portfolio history
    if requesting_user_id != user_id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    try:
        history = calculate_portfolio_history(user_id)
        response = jsonify(history)
        # Prevent caching to ensure fresh data after transactions
        response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
        return response, 200
    except Exception as e:
        return jsonify({'error': f'Failed to calculate portfolio history: {str(e)}'}), 500


@routes_bp.route('/accounts', methods=['POST'])
@jwt_required()
def create_account():
    """Create an account for the authenticated user (only one account per user)"""
    user_id = get_jwt_identity()
    
    # Check if account already exists
    existing_account = Account.query.filter_by(user_id=user_id).first()
    if existing_account:
        return jsonify({'error': 'Account already exists for this user'}), 400
    
    data = request.get_json()
    account = Account(
        user_id=user_id,
        balance=data.get('balance', 0.00)
    )
    db.session.add(account)
    db.session.commit()
    
    return jsonify({
        'message': 'Account created successfully',
        'user_id': account.user_id,
        'balance': float(account.balance)
    }), 201


@routes_bp.route('/accounts', methods=['PUT'])
@jwt_required()
def update_account():
    """Update the account balance for the authenticated user"""
    user_id = get_jwt_identity()
    account = Account.query.filter_by(user_id=user_id).first()
    
    if not account:
        return jsonify({'error': 'Account not found'}), 404
    
    data = request.get_json()
    if 'balance' in data:
        account.balance = data['balance']
    
    db.session.commit()
    
    return jsonify({
        'message': 'Account updated successfully',
        'user_id': account.user_id,
        'balance': float(account.balance),
        'updated_at': account.updated_at.isoformat() if account.updated_at else None
    }), 200


# =========================
#  HOLDING ROUTES
# =========================

@routes_bp.route('/holdings', methods=['GET'])
@jwt_required()
def get_user_holdings():
    """Get all holdings for the authenticated user, sorted alphabetically by stock symbol"""
    user_id = get_jwt_identity()
    
    # Query holdings from MySQL
    holdings = Holding.query.filter(Holding.user_id == user_id).all()
    
    holdings_data = []
    for holding in holdings:
        stock = db.session.get(Stock, holding.stock_id)
        
        # Calculate average purchase price from transactions
        transactions = Transaction.query.filter(
            Transaction.user_id == user_id,
            Transaction.stock_id == holding.stock_id,
            Transaction.transaction_type == 'buy'
        ).all()
        
        total_cost = sum(float(t.price_transac) * t.quantity_transac for t in transactions)
        total_shares = sum(t.quantity_transac for t in transactions)
        avg_purchase_price = total_cost / total_shares if total_shares > 0 else 0
        
        # Calculate growth percentage
        current_price = float(stock.price) if stock and stock.price else 0
        growth_percent = ((current_price - avg_purchase_price) / avg_purchase_price * 100) if avg_purchase_price > 0 else 0
        
        holdings_data.append({
            'holding_id': holding.holding_id,
            'user_id': holding.user_id,
            'stock_id': holding.stock_id,
            'stock_symbol': stock.symbol if stock else None,
            'stock_company': stock.company if stock else None,
            'stock_price': current_price,
            'asset_class': (stock.asset_class or 'equity') if stock else None,
            'quantity': holding.quantity,
            'purchase_price': round(avg_purchase_price, 2),
            'growth_percent': round(growth_percent, 2),
            'updated_at': holding.updated_at.isoformat() if holding.updated_at else None
        })
    
    # Sort by stock symbol
    holdings_data.sort(key=lambda x: x['stock_symbol'] or '')
    
    response = jsonify(holdings_data)
    # Prevent caching to ensure fresh data after transactions
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response, 200


@routes_bp.route('/holdings/<int:user_id>', methods=['GET'])
@jwt_required()
def get_holdings_by_user_id(user_id):
    """Get holdings by user_id (with authorization check)"""
    requesting_user_id = int(get_jwt_identity())
    
    # Authorization: user can only access their own holdings
    if requesting_user_id != user_id:
        return jsonify({'error': 'Unauthorized'}), 403
    
    # Query holdings from MySQL
    holdings = Holding.query.filter(Holding.user_id == user_id).all()
    
    holdings_data = []
    for holding in holdings:
        stock = db.session.get(Stock, holding.stock_id)
        
        # Calculate average purchase price from transactions
        transactions = Transaction.query.filter(
            Transaction.user_id == user_id,
            Transaction.stock_id == holding.stock_id,
            Transaction.transaction_type == 'buy'
        ).all()
        
        total_cost = sum(float(t.price_transac) * t.quantity_transac for t in transactions)
        total_shares = sum(t.quantity_transac for t in transactions)
        avg_purchase_price = total_cost / total_shares if total_shares > 0 else 0
        
        # Calculate growth percentage
        current_price = float(stock.price) if stock and stock.price else 0
        growth_percent = ((current_price - avg_purchase_price) / avg_purchase_price * 100) if avg_purchase_price > 0 else 0
        
        holdings_data.append({
            'holding_id': holding.holding_id,
            'user_id': holding.user_id,
            'stock_id': holding.stock_id,
            'stock_symbol': stock.symbol if stock else None,
            'stock_company': stock.company if stock else None,
            'stock_price': current_price,
            'asset_class': (stock.asset_class or 'equity') if stock else None,
            'quantity': holding.quantity,
            'purchase_price': round(avg_purchase_price, 2),
            'growth_percent': round(growth_percent, 2),
            'updated_at': holding.updated_at.isoformat() if holding.updated_at else None
        })
    
    # Sort by stock symbol
    holdings_data.sort(key=lambda x: x['stock_symbol'] or '')
    
    response = jsonify(holdings_data)
    # Prevent caching to ensure fresh data after transactions
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response, 200


@routes_bp.route('/holdings', methods=['POST'])
@jwt_required()
def create_or_update_holding():
    """Create or update a holding for the authenticated user"""
    user_id = get_jwt_identity()
    data = request.get_json()
    
    stock_id = data.get('stock_id')
    quantity = data.get('quantity', 0)
    
    if not stock_id:
        return jsonify({'error': 'stock_id is required'}), 400
    
    stock = db.session.get(Stock, stock_id)
    if not stock:
        return jsonify({'error': 'Stock not found'}), 404
    
    # Check if holding already exists
    holding = Holding.query.filter_by(user_id=user_id, stock_id=stock_id).first()
    
    if holding:
        # Update existing holding
        holding.quantity = quantity
        message = 'Holding updated successfully'
    else:
        # Create new holding
        holding = Holding(
            user_id=user_id,
            stock_id=stock_id,
            quantity=quantity
        )
        db.session.add(holding)
        message = 'Holding created successfully'
    
    db.session.commit()
    
    return jsonify({
        'message': message,
        'holding_id': holding.holding_id,
        'user_id': holding.user_id,
        'stock_id': holding.stock_id,
        'quantity': holding.quantity
    }), 201


@routes_bp.route('/holdings/<int:holding_id>', methods=['DELETE'])
@jwt_required()
def delete_holding(holding_id):
    """Delete a specific holding for the authenticated user"""
    user_id = get_jwt_identity()
    holding = Holding.query.filter_by(holding_id=holding_id, user_id=user_id).first()
    
    if not holding:
        return jsonify({'error': 'Holding not found'}), 404
    
    db.session.delete(holding)
    db.session.commit()
    
    return jsonify({'message': 'Holding deleted successfully'}), 200


# =========================
#  WATCHLIST ROUTES
# =========================

@routes_bp.route('/watchlist', methods=['GET'])
@jwt_required()
def get_watchlist():
    """Get all watched stocks for the authenticated user, with day change."""
    user_id = int(get_jwt_identity())

    stocks = db.session.execute(
        select(Stock)
        .join(Watchlist, Stock.stock_id == Watchlist.stock_id)
        .where(Watchlist.user_id == user_id)
        .order_by(Stock.symbol)
    ).scalars().all()

    response = jsonify(_stocks_to_json(stocks))
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return response, 200


@routes_bp.route('/watchlist', methods=['POST'])
@jwt_required()
def add_to_watchlist():
    """Add a stock to the authenticated user's watchlist. Body: {"stock_id": 1} or {"symbol": "AAPL"}."""
    user_id = int(get_jwt_identity())
    data = request.get_json() or {}

    stock = None
    if data.get('stock_id'):
        stock = db.session.get(Stock, data['stock_id'])
    elif data.get('symbol'):
        stock = db.session.execute(
            select(Stock).where(Stock.symbol == str(data['symbol']).upper())
        ).scalar_one_or_none()

    if not stock:
        return jsonify({'error': 'Stock not found'}), 404

    existing = Watchlist.query.filter_by(user_id=user_id, stock_id=stock.stock_id).first()
    if existing:
        return jsonify({'message': 'Already in watchlist', 'stock_id': stock.stock_id}), 200

    db.session.add(Watchlist(user_id=user_id, stock_id=stock.stock_id))
    db.session.commit()

    return jsonify({'message': 'Added to watchlist', 'stock_id': stock.stock_id}), 201


@routes_bp.route('/watchlist/<int:stock_id>', methods=['DELETE'])
@jwt_required()
def remove_from_watchlist(stock_id):
    """Remove a stock from the authenticated user's watchlist."""
    user_id = int(get_jwt_identity())

    entry = Watchlist.query.filter_by(user_id=user_id, stock_id=stock_id).first()
    if not entry:
        return jsonify({'error': 'Stock not in watchlist'}), 404

    db.session.delete(entry)
    db.session.commit()

    return jsonify({'message': 'Removed from watchlist', 'stock_id': stock_id}), 200


@cron_bp.route("/cron/daily", methods=["POST"])
def cron_daily():
    """
    Endpoint triggered by Vercel Cron once per day.
    Uses a secret header for basic protection.
    """
    # Read header from request
    auth_header = request.headers.get("X-CRON-SECRET")

    # If secret exists in env, require match
    if CRON_SECRET and auth_header != CRON_SECRET:
        return jsonify({"error": "unauthorized"}), 401

    # Run the job
    result = run_daily_job()

    return jsonify({"status": "ok", "result": result}), 200