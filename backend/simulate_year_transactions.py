"""
Simulate a year of stock transactions for a user.
Uses historical prices from the SQLite MarketData table.
"""
from flask_app.app import create_app, db
from flask_app.app.models import Stock, MarketData, Transaction, Account, Holding
from sqlalchemy import select
from datetime import datetime, timedelta
from decimal import Decimal
import random

app = create_app()


def get_stock_price_on_date(symbol, target_date):
    """Get the closing price of a stock on a specific date."""
    start_datetime = datetime.combine(target_date, datetime.min.time())
    end_datetime = datetime.combine(target_date, datetime.max.time())

    market_data = db.session.execute(
        select(MarketData)
        .where(
            MarketData.instrument == symbol,
            MarketData.datetime >= start_datetime,
            MarketData.datetime <= end_datetime
        )
    ).scalar_one_or_none()

    if market_data and market_data.close:
        return float(market_data.close)

    for i in range(1, 8):
        prev_date = target_date - timedelta(days=i)
        start_datetime = datetime.combine(prev_date, datetime.min.time())
        end_datetime = datetime.combine(prev_date, datetime.max.time())

        market_data = db.session.execute(
            select(MarketData)
            .where(
                MarketData.instrument == symbol,
                MarketData.datetime >= start_datetime,
                MarketData.datetime <= end_datetime
            )
        ).scalar_one_or_none()

        if market_data and market_data.close:
            return float(market_data.close)

    stock = db.session.execute(
        select(Stock).where(Stock.symbol == symbol)
    ).scalar_one_or_none()
    if stock and stock.price:
        return float(stock.price)

    return None


def simulate_transactions():
    with app.app_context():
        user_id = 23

        account = Account.query.filter_by(user_id=user_id).first()
        if not account:
            print("Account not found!")
            return

        if not isinstance(account.balance, Decimal):
            account.balance = Decimal(str(account.balance))

        print(f"Initial account balance: ${account.balance}")

        print("\nClearing existing transactions and holdings...")
        Holding.query.filter_by(user_id=user_id).delete()
        Transaction.query.filter_by(user_id=user_id).delete()
        db.session.commit()

        stocks = db.session.execute(select(Stock).limit(20)).scalars().all()
        selected_stocks = random.sample(stocks, min(10, len(stocks)))

        print(f"\nSelected stocks: {[s.symbol for s in selected_stocks]}")

        transactions_data = []
        start_date = datetime(2025, 1, 15).date()
        end_date = datetime(2025, 12, 5).date()

        current_holdings = {}

        for stock in selected_stocks:
            num_buys = random.randint(1, 3)

            for _ in range(num_buys):
                days_diff = (end_date - start_date).days
                random_days = random.randint(0, days_diff - 30)
                transaction_date = start_date + timedelta(days=random_days)

                price = get_stock_price_on_date(stock.symbol, transaction_date)

                if not price:
                    print(f"  No price data for {stock.symbol} on {transaction_date}, skipping...")
                    continue

                quantity = random.randint(1, 5)

                transactions_data.append({
                    'stock_id': stock.stock_id,
                    'symbol': stock.symbol,
                    'date': transaction_date,
                    'type': 'buy',
                    'quantity': quantity,
                    'price': price
                })

                if stock.stock_id not in current_holdings:
                    current_holdings[stock.stock_id] = 0
                current_holdings[stock.stock_id] += quantity

        stocks_to_sell = random.sample(list(current_holdings.keys()),
                                       max(1, len(current_holdings) // 3))

        for stock_id in stocks_to_sell:
            stock = next(s for s in selected_stocks if s.stock_id == stock_id)

            buy_transactions = [t for t in transactions_data
                              if t['stock_id'] == stock_id and t['type'] == 'buy']

            if not buy_transactions:
                continue

            earliest_buy = min(t['date'] for t in buy_transactions)
            latest_sell_date = end_date - timedelta(days=10)

            if earliest_buy >= latest_sell_date:
                continue

            days_diff = (latest_sell_date - earliest_buy).days
            sell_date = earliest_buy + timedelta(days=random.randint(30, days_diff))

            price = get_stock_price_on_date(stock.symbol, sell_date)

            if not price:
                print(f"  No price data for {stock.symbol} on {sell_date}, skipping sell...")
                continue

            max_shares = current_holdings[stock_id]
            quantity = random.randint(1, max_shares)

            transactions_data.append({
                'stock_id': stock_id,
                'symbol': stock.symbol,
                'date': sell_date,
                'type': 'sell',
                'quantity': quantity,
                'price': price
            })

            current_holdings[stock_id] -= quantity

        transactions_data.sort(key=lambda x: x['date'])

        print(f"\nExecuting {len(transactions_data)} transactions...")
        print("-" * 80)

        for i, txn_data in enumerate(transactions_data, 1):
            stock_id = txn_data['stock_id']
            txn_type = txn_data['type']
            quantity = txn_data['quantity']
            price = Decimal(str(txn_data['price']))
            txn_date = datetime.combine(txn_data['date'], datetime.now().time())
            total_cost = price * quantity

            print(f"{i}. {txn_data['date']} | {txn_type.upper():4} {quantity:2} {txn_data['symbol']:6} @ ${price:8.2f} | Total: ${total_cost:10.2f}")

            transaction = Transaction(
                user_id=user_id,
                stock_id=stock_id,
                transaction_type=txn_type,
                quantity_transac=quantity,
                price_transac=price,
                date_transac=txn_date
            )
            db.session.add(transaction)

            if txn_type == 'buy':
                account.balance = Decimal(str(account.balance)) - total_cost
            else:
                account.balance = Decimal(str(account.balance)) + total_cost

            holding = Holding.query.filter_by(user_id=user_id, stock_id=stock_id).first()

            if txn_type == 'buy':
                if holding:
                    holding.quantity += quantity
                else:
                    holding = Holding(user_id=user_id, stock_id=stock_id, quantity=quantity)
                    db.session.add(holding)
            else:
                if holding:
                    holding.quantity -= quantity
                    if holding.quantity == 0:
                        db.session.delete(holding)

        db.session.commit()

        print("-" * 80)
        print(f"\nSimulation complete!")
        print(f"Final account balance: ${account.balance}")

        holdings = Holding.query.filter_by(user_id=user_id).all()
        print(f"\nFinal holdings ({len(holdings)} stocks):")
        total_value = 0
        for holding in holdings:
            stock = db.session.get(Stock, holding.stock_id)
            if stock:
                current_price = float(stock.price) if stock.price else 0
                value = current_price * holding.quantity
                total_value += value
                print(f"  {stock.symbol:6} | {holding.quantity:2} shares @ ${current_price:8.2f} = ${value:10.2f}")

        print(f"\nTotal portfolio value: ${total_value:.2f}")
        print(f"Total account value: ${float(account.balance) + total_value:.2f}")


if __name__ == '__main__':
    simulate_transactions()
