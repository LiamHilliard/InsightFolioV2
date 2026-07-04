import React from 'react';
import { TrendingUp, TrendingDown, Star } from 'lucide-react';
import { assetClassLabel, assetClassStat } from '../../utils/assetClasses';
import './StockCard.css';

export type StockCardProps = {
  symbol: string;
  company: string;
  price: number;
  sector: string;
  sub_sector: string;
  change: number;
  changePercent: number;
  stock_id?: number;
  assetClass?: string;
  expenseRatio?: number | null;
  yieldPct?: number | null;
  duration?: number | null;
  category?: string | null;
  mlScore?: number;
  rank?: number;
  isWatched?: boolean;
  onSelect?: () => void;
  onToggleWatch?: () => void;
};

const StockCard: React.FC<StockCardProps> = ({
  symbol,
  company,
  price,
  sector,
  sub_sector,
  change,
  changePercent,
  assetClass,
  expenseRatio,
  yieldPct,
  duration,
  category,
  mlScore,
  rank,
  isWatched,
  onSelect,
  onToggleWatch
}) => {
  const isPositive = change >= 0;
  const trendIcon = isPositive ? (
    <TrendingUp className="stock-card__trend-icon" aria-hidden="true" />
  ) : (
    <TrendingDown className="stock-card__trend-icon" aria-hidden="true" />
  );

  const formatSigned = (value: number) => {
    const sign = value > 0 ? '+' : value < 0 ? '-' : '';
    return `${sign}${Math.abs(value).toFixed(2)}`;
  };

  const classStat = assetClassStat({ assetClass, expenseRatio, yieldPct, duration, category });

  return (
    <article
      className={`stock-card ${isPositive ? 'stock-card--up' : 'stock-card--down'}`}
      onClick={onSelect}
      role={onSelect ? 'button' : undefined}
      tabIndex={onSelect ? 0 : undefined}
      onKeyDown={(e) => {
        if (!onSelect) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect();
        }
      }}
    >
      <header className="stock-card__header">
        <div>
          <div className="stock-card__symbol-row">
            <h3 className="stock-card__symbol">{symbol}</h3>
            <span className={`stock-card__badge stock-card__badge--${assetClass ?? 'equity'}`}>
              {assetClassLabel(assetClass)}
            </span>
          </div>
          <p className="stock-card__company">{company}</p>
          {classStat && <p className="stock-card__class-stat">{classStat}</p>}
        </div>
        <div className="stock-card__header-actions">
          {onToggleWatch && (
            <button
              type="button"
              className={`stock-card__watch ${isWatched ? 'stock-card__watch--active' : ''}`}
              aria-label={isWatched ? `Remove ${symbol} from watchlist` : `Add ${symbol} to watchlist`}
              aria-pressed={isWatched}
              onClick={(e) => {
                e.stopPropagation();
                onToggleWatch();
              }}
              onKeyDown={(e) => e.stopPropagation()}
            >
              <Star className="stock-card__watch-icon" aria-hidden="true" />
            </button>
          )}
          <span className="stock-card__trend" aria-hidden="true">
            {trendIcon}
          </span>
        </div>
      </header>
      {(rank !== undefined || mlScore !== undefined) && (
        <div className="stock-card__score">
          {rank !== undefined && <span className="stock-card__score-rank">#{rank}</span>}
          {mlScore !== undefined && (
            <span className="stock-card__score-value">ML score {mlScore.toFixed(4)}</span>
          )}
        </div>
      )}
      <div className="stock-card__metrics">
        <div className="stock-card__price">${price.toFixed(2)}</div>
        <div className="stock-card__change">
          <span
            className={`stock-card__change-value ${
              change >= 0 ? 'stock-card__change-value--up' : 'stock-card__change-value--down'
            }`}
          >
            {formatSigned(change)}
          </span>
          <span
            className={`stock-card__change-value ${
              changePercent >= 0 ? 'stock-card__change-value--up' : 'stock-card__change-value--down'
            }`}
          >
            {`${formatSigned(changePercent)}%`}
          </span>
        </div>
      </div>
    </article>
  );
};

export default StockCard;
