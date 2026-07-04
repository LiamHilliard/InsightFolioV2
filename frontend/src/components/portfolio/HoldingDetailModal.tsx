import React, { useEffect, useRef, useState } from 'react';
import { Star } from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from 'recharts';
import { Holding } from './HoldingsSection';
import type { PerformancePoint } from './BalanceSection';
import './HoldingDetailModal.css';

type HoldingDetailModalProps = {
  holding: Holding | null;
  data: PerformancePoint[];
  isOpen: boolean;
  onClose: () => void;
  onBuy?: (stockId: number, quantity: number) => Promise<void>;
  onSell?: (stockId: number, quantity: number) => Promise<void>;
  isInHoldings?: boolean;
  currentPrice?: number;
  stockId?: number;
  sector?: string;
  dayChange?: number;
  dayChangePercent?: number;
  mlScore?: number;
  isWatched?: boolean;
  onToggleWatch?: () => void;
};

const HoldingDetailModal: React.FC<HoldingDetailModalProps> = ({
  holding,
  data,
  isOpen,
  onClose,
  onBuy,
  onSell,
  isInHoldings = false,
  currentPrice,
  stockId,
  sector,
  dayChange,
  dayChangePercent,
  mlScore,
  isWatched,
  onToggleWatch
}) => {
  const [quantity, setQuantity] = useState<number>(1);
  const [isProcessing, setIsProcessing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!isOpen) return;
    closeButtonRef.current?.focus();
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen || !holding) {
    return null;
  }

  const price = currentPrice || holding.value / (holding.shares || 1);
  const totalCost = price * quantity;
  const canSell = isInHoldings && holding.shares > 0;

  const handleBuy = async () => {
    if (!onBuy || quantity <= 0 || !stockId) return;

    setIsProcessing(true);
    setError(null);

    try {
      await onBuy(stockId, quantity);
      setQuantity(1);
      onClose();
    } catch (err: any) {
      setError(err.message || 'Failed to buy stock');
    } finally {
      setIsProcessing(false);
    }
  };

  const handleSell = async () => {
    if (!onSell || quantity <= 0 || !stockId) return;

    if (quantity > holding.shares) {
      setError(`Cannot sell more than ${holding.shares} shares`);
      return;
    }

    setIsProcessing(true);
    setError(null);

    try {
      await onSell(stockId, quantity);
      setQuantity(1);
      onClose();
    } catch (err: any) {
      setError(err.message || 'Failed to sell stock');
    } finally {
      setIsProcessing(false);
    }
  };

  const formatSigned = (value: number) => {
    const sign = value > 0 ? '+' : value < 0 ? '-' : '';
    return `${sign}${Math.abs(value).toFixed(2)}`;
  };

  return (
    <div className="portfolio-modal-overlay" role="dialog" aria-modal="true" aria-label="Holding details">
      <div className="portfolio-modal">
        <header className="portfolio-modal__header">
          <div>
            <h3 className="portfolio-modal__title">
              {holding.company} ({holding.symbol})
            </h3>
            {(sector || dayChange !== undefined || mlScore !== undefined) && (
              <p className="portfolio-modal__subtitle">
                {sector && sector !== 'N/A' && <span>{sector}</span>}
                {dayChange !== undefined && dayChangePercent !== undefined && (
                  <span
                    className={
                      dayChange >= 0
                        ? 'portfolio-modal__day-change--up'
                        : 'portfolio-modal__day-change--down'
                    }
                  >
                    Today {formatSigned(dayChange)} ({formatSigned(dayChangePercent)}%)
                  </span>
                )}
                {mlScore !== undefined && <span>ML score {mlScore.toFixed(4)}</span>}
              </p>
            )}
          </div>
          <div className="portfolio-modal__header-actions">
            {onToggleWatch && (
              <button
                type="button"
                className={`portfolio-modal__watch ${isWatched ? 'portfolio-modal__watch--active' : ''}`}
                aria-label={isWatched ? 'Remove from watchlist' : 'Add to watchlist'}
                aria-pressed={isWatched}
                onClick={onToggleWatch}
              >
                <Star aria-hidden="true" />
              </button>
            )}
            <button
              className="portfolio-modal__close"
              type="button"
              onClick={onClose}
              aria-label="Close"
              ref={closeButtonRef}
            >
              ×
            </button>
          </div>
        </header>

        {error && (
          <div className="portfolio-modal__error" role="alert">
            {error}
          </div>
        )}

        {(onBuy || onSell) && (
          <div className="portfolio-modal__transaction">
            <div className="portfolio-modal__quantity-group">
              <label className="portfolio-modal__label">Quantity</label>
              <input
                type="number"
                min="1"
                value={quantity}
                onChange={(e) => {
                  const value = e.target.value;
                  if (value === '' || value === '0') {
                    setQuantity(1);
                  } else {
                    setQuantity(parseInt(value) || 1);
                  }
                }}
                className="portfolio-modal__quantity-input"
                disabled={isProcessing}
              />
            </div>
            <div className="portfolio-modal__transaction-info">
              <span>Price per share: ${price.toFixed(2)}</span>
              <span className="portfolio-modal__total">Total: ${totalCost.toFixed(2)}</span>
            </div>
            <div className="portfolio-modal__actions">
              {onBuy && (
                <button
                  type="button"
                  className="portfolio-modal__primary"
                  onClick={handleBuy}
                  disabled={isProcessing || quantity <= 0}
                >
                  {isProcessing ? 'Processing...' : 'Buy'}
                </button>
              )}
              {isInHoldings && onSell && (
                <button
                  type="button"
                  className="portfolio-modal__danger"
                  onClick={handleSell}
                  disabled={isProcessing || quantity <= 0 || !canSell}
                  title={canSell ? undefined : 'No shares to sell'}
                >
                  {isProcessing ? 'Processing...' : 'Sell'}
                </button>
              )}
            </div>
          </div>
        )}

        <div className="portfolio__modal">
          <div className="portfolio__modal-info">
            <div>
              <p className="portfolio__label">Amount held</p>
              <p className="portfolio__modal-value">
                ${holding.value.toLocaleString(undefined, { minimumFractionDigits: 2 })}
              </p>
            </div>
            <div>
              <p className="portfolio__label">Shares</p>
              <p className="portfolio__modal-value">{holding.shares}</p>
            </div>
            <div>
              <p className="portfolio__label">{isInHoldings ? 'Growth' : 'Price per share'}</p>
              {isInHoldings ? (
                <p
                  className={`portfolio__modal-badge ${
                    holding.growthPercent >= 0 ? 'portfolio__modal-badge--up' : 'portfolio__modal-badge--down'
                  }`}
                >
                  {holding.growthPercent >= 0 ? '+' : ''}
                  {holding.growthPercent.toFixed(1)}%
                </p>
              ) : (
                <p className="portfolio__modal-value">
                  ${price.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </p>
              )}
            </div>
          </div>

          <div className="portfolio__modal-chart">
            {data.length === 0 ? (
              <p className="portfolio-modal__chart-empty">No price history available.</p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={data} margin={{ top: 10, right: 10, left: 0, bottom: 10 }}>
                  <defs>
                    <linearGradient id="holdingArea" x1="0" x2="0" y1="0" y2="1">
                      <stop offset="0%" stopColor="#206f27" stopOpacity={0.35} />
                      <stop offset="100%" stopColor="#206f27" stopOpacity={0.06} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(33, 34, 39, 0.12)" />
                  <XAxis
                    dataKey="label"
                    tick={{ fill: 'rgba(33, 34, 39, 0.65)', fontWeight: 600, fontSize: 12 }}
                    axisLine={{ stroke: 'rgba(33, 34, 39, 0.2)' }}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fill: 'rgba(33, 34, 39, 0.65)', fontWeight: 600, fontSize: 12 }}
                    axisLine={{ stroke: 'rgba(33, 34, 39, 0.2)' }}
                    tickLine={false}
                    domain={['auto', 'auto']}
                    tickFormatter={(value: number) =>
                      value >= 1000 ? `$${(value / 1000).toFixed(1)}k` : `$${value.toFixed(0)}`
                    }
                  />
                  <Tooltip
                    formatter={(val: number) => `$${val.toLocaleString()}`}
                    contentStyle={{ borderRadius: 12, border: '1px solid rgba(33, 34, 39, 0.12)' }}
                  />
                  <Area
                    type="monotone"
                    dataKey="value"
                    stroke="#206f27"
                    fill="url(#holdingArea)"
                    strokeWidth={3}
                    dot={false}
                    activeDot={{ r: 6, stroke: '#ffffff', strokeWidth: 2 }}
                  />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default HoldingDetailModal;
