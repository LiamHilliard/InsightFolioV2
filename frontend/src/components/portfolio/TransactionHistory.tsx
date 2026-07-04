import React, { useMemo, useState } from 'react';
import { TransactionHistoryItem } from '../../services/transactionService';

type TransactionHistoryProps = {
  transactions: TransactionHistoryItem[];
};

type TypeFilter = 'all' | 'buy' | 'sell';

const PAGE_SIZE = 10;

const TransactionHistory: React.FC<TransactionHistoryProps> = ({ transactions }) => {
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all');
  const [visibleCount, setVisibleCount] = useState(PAGE_SIZE);

  const filtered = useMemo(
    () =>
      typeFilter === 'all'
        ? transactions
        : transactions.filter((t) => t.transaction_type === typeFilter),
    [transactions, typeFilter]
  );

  const visible = filtered.slice(0, visibleCount);

  const handleFilterChange = (filter: TypeFilter) => {
    setTypeFilter(filter);
    setVisibleCount(PAGE_SIZE);
  };

  return (
    <section className="portfolio__list-section">
      <header className="portfolio__list-header">
        <h2 style={{ margin: 0 }}>Transaction History</h2>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <div className="portfolio__time-filters">
            {(['all', 'buy', 'sell'] as TypeFilter[]).map((filter) => (
              <button
                key={filter}
                type="button"
                className={`portfolio__time-filter ${
                  typeFilter === filter ? 'portfolio__time-filter--active' : ''
                }`}
                onClick={() => handleFilterChange(filter)}
              >
                {filter === 'all' ? 'All' : filter === 'buy' ? 'Buys' : 'Sells'}
              </button>
            ))}
          </div>
          <span className="portfolio__label portfolio__label--muted">
            {filtered.length} transaction{filtered.length !== 1 ? 's' : ''}
          </span>
        </div>
      </header>

      {filtered.length === 0 ? (
        <p style={{ color: 'rgba(33, 34, 39, 0.65)', padding: '1rem 0' }}>
          {transactions.length === 0
            ? 'No transactions yet. Buy your first stock to get started.'
            : `No ${typeFilter} transactions.`}
        </p>
      ) : (
        <>
          <div className="stock-list portfolio__list">
            <div className="stock-list__row stock-list__row--header portfolio__txn-row">
              <span role="columnheader">Date</span>
              <span role="columnheader">Type</span>
              <span role="columnheader">Symbol</span>
              <span role="columnheader">Qty</span>
              <span role="columnheader">Price</span>
              <span role="columnheader">Total</span>
            </div>
            {visible.map((txn) => (
              <div
                key={txn.transaction_id}
                className="stock-list__row portfolio__txn-row"
                role="row"
              >
                <span role="cell" className="stock-list__cell">
                  {new Date(txn.date).toLocaleDateString('en-US', {
                    month: 'short',
                    day: 'numeric',
                    year: 'numeric',
                  })}
                </span>
                <span
                  role="cell"
                  className="stock-list__cell"
                  style={{
                    fontWeight: 700,
                    color: txn.transaction_type === 'buy' ? '#206f27' : '#d64545',
                  }}
                >
                  {txn.transaction_type.toUpperCase()}
                </span>
                <span role="cell" className="stock-list__cell stock-list__cell--symbol">
                  {txn.stock_symbol}
                </span>
                <span role="cell" className="stock-list__cell">
                  {txn.quantity}
                </span>
                <span role="cell" className="stock-list__cell">
                  ${txn.price.toFixed(2)}
                </span>
                <span role="cell" className="stock-list__cell" style={{ fontWeight: 600 }}>
                  ${(txn.price * txn.quantity).toLocaleString(undefined, {
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                  })}
                </span>
              </div>
            ))}
          </div>
          {filtered.length > visibleCount && (
            <button
              type="button"
              className="dashboard__retry"
              style={{ alignSelf: 'center', marginTop: '12px' }}
              onClick={() => setVisibleCount((c) => c + PAGE_SIZE)}
            >
              Show more ({filtered.length - visibleCount} remaining)
            </button>
          )}
        </>
      )}
    </section>
  );
};

export default TransactionHistory;
