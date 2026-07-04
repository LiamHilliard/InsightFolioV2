import React, { useCallback, useEffect, useMemo, useState } from 'react';
import TopNav from '../../components/layout/TopNav';
import StockSection from '../../components/layout/StockSection';
import type { StockCardProps } from '../../components/layout/StockCard';
import SearchBar from '../../components/dashboard/SearchBar';
import ModalContainer from '../../components/ui/ModalContainer';
import type { FilterValues } from '../../components/form/FilterButton';
import HoldingDetailModal from '../../components/portfolio/HoldingDetailModal';
import type { Holding } from '../../components/portfolio/HoldingsSection';
import type { PerformancePoint } from '../../components/portfolio/BalanceSection';
import apiClient from '../../services/apiClient';
import { processTransaction, getStockBySymbol, getStockPriceHistory } from '../../services/transactionService';
import { getWatchlist, addToWatchlist, removeFromWatchlist } from '../../services/watchlistService';
import { useAuth } from '../../contexts/AuthContext';
import { useToast } from '../../contexts/ToastContext';
import { ASSET_CLASS_TABS, AssetClassTabId } from '../../utils/assetClasses';
import './Dashboard.css';

type Stock = StockCardProps;

type RiskProfileId = 'conservative' | 'balanced' | 'aggressive';

const RISK_OPTIONS: Array<{ id: RiskProfileId; label: string; description: string }> = [
  {
    id: 'conservative',
    label: 'Conservative',
    description: 'Mostly bonds and funds — steadier value, lower growth.',
  },
  {
    id: 'balanced',
    label: 'Balanced',
    description: 'A mix of stocks, funds, and bonds — growth with a cushion.',
  },
  {
    id: 'aggressive',
    label: 'Aggressive',
    description: 'Stock- and crypto-heavy — higher growth potential, bigger swings.',
  },
];

type TimeHorizonId = 'short' | 'medium' | 'long';

const HORIZON_OPTIONS: Array<{ id: TimeHorizonId; label: string; description: string }> = [
  { id: 'short', label: 'Short', description: 'Exiting within 5 years — fast movers over slow compounders.' },
  { id: 'medium', label: 'Medium', description: 'A 5 to 20 year plan — growth with diversification.' },
  { id: 'long', label: 'Long', description: '20+ years — let diversified holdings compound.' },
];

const mapStockResponse = (stock: any, rank?: number): Stock => ({
  stock_id: stock.stock_id,
  symbol: stock.symbol,
  company: stock.company,
  price: stock.price,
  sector: stock.sector || 'N/A',
  sub_sector: stock.sub_sector || 'N/A',
  change: stock.change ?? 0,
  changePercent: stock.change_pct ?? 0,
  assetClass: stock.asset_class ?? 'equity',
  expenseRatio: stock.expense_ratio ?? null,
  yieldPct: stock.yield_pct ?? null,
  duration: stock.duration ?? null,
  category: stock.category ?? null,
  mlScore: typeof stock.ml_score === 'number' ? stock.ml_score : undefined,
  rank,
});

const Dashboard: React.FC = () => {
  const { user } = useAuth();
  const { showToast } = useToast();

  const [isSearchModalOpen, setSearchModalOpen] = useState(false);
  const [searchResults, setSearchResults] = useState<Stock[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [popularStocks, setPopularStocks] = useState<Stock[]>([]);
  const [popularLoading, setPopularLoading] = useState(true);
  const [popularError, setPopularError] = useState<string | null>(null);
  const [recommendedStocks, setRecommendedStocks] = useState<Stock[]>([]);
  const [recommendedLoading, setRecommendedLoading] = useState(true);
  const [recommendedError, setRecommendedError] = useState<string | null>(null);
  const [riskProfile, setRiskProfile] = useState<RiskProfileId>('balanced');
  const [timeHorizon, setTimeHorizon] = useState<TimeHorizonId>('medium');
  const [selectedStock, setSelectedStock] = useState<Stock | null>(null);
  const [selectedStockId, setSelectedStockId] = useState<number | null>(null);
  const [isHoldingModalOpen, setHoldingModalOpen] = useState(false);
  const [modalChartData, setModalChartData] = useState<PerformancePoint[]>([]);
  const [watchedIds, setWatchedIds] = useState<Set<number>>(new Set());
  const [assetTab, setAssetTab] = useState<AssetClassTabId>('all');

  const userId = user?.id || 0;
  const activeTab = ASSET_CLASS_TABS.find((t) => t.id === assetTab) ?? ASSET_CLASS_TABS[0];
  const assetClassParam = activeTab.apiValue || undefined;
  const nounPlural = `${activeTab.noun}s`;
  const nounTitle = `${activeTab.noun[0].toUpperCase()}${activeTab.noun.slice(1)}s`;

  const holdingFromStock = (stock: Stock): Holding => ({
    symbol: stock.symbol,
    company: stock.company,
    shares: 0,
    value: 0,
    growthPercent: stock.changePercent,
    stock_id: stock.stock_id,
  });

  const fetchPopular = useCallback(async () => {
    setPopularLoading(true);
    setPopularError(null);
    try {
      const response = await apiClient.get('/popular', {
        params: { limit: 6, asset_class: assetClassParam },
      });
      setPopularStocks((response.data ?? []).map((s: any) => mapStockResponse(s)));
    } catch (error) {
      console.error('Failed to load popular stocks', error);
      setPopularError(`Could not load popular ${nounPlural}.`);
      setPopularStocks([]);
    } finally {
      setPopularLoading(false);
    }
  }, [assetClassParam, nounPlural]);

  // Recommendations span every asset class (mix set by the risk profile and
  // time horizon), so they don't follow the asset-class tabs.
  const fetchRecommendations = useCallback(async () => {
    setRecommendedLoading(true);
    setRecommendedError(null);
    try {
      const response = await apiClient.get('/recommendations', {
        params: { limit: 10, risk: riskProfile, horizon: timeHorizon },
      });
      setRecommendedStocks(
        (response.data ?? []).map((s: any, idx: number) =>
          mapStockResponse(s, typeof s.composite_score === 'number' ? idx + 1 : undefined)
        )
      );
    } catch (error) {
      console.error('Failed to load recommended investments', error);
      setRecommendedError('Could not load recommended investments.');
      setRecommendedStocks([]);
    } finally {
      setRecommendedLoading(false);
    }
  }, [riskProfile, timeHorizon]);

  const fetchWatchlist = useCallback(async () => {
    try {
      const stocks = await getWatchlist();
      setWatchedIds(new Set(stocks.map((s) => s.stock_id)));
    } catch (error) {
      console.error('Failed to load watchlist', error);
    }
  }, []);

  useEffect(() => {
    fetchPopular();
    fetchWatchlist();
  }, [fetchPopular, fetchWatchlist]);

  useEffect(() => {
    fetchRecommendations();
  }, [fetchRecommendations]);

  const handleSearch = async (searchText: string, filters: FilterValues) => {
    setSearchModalOpen(true);
    setIsSearching(true);
    setSearchError(null);

    try {
      const payload = {
        text: searchText,
        filters: {
          country: filters.activeFilters.country ? filters.country.join(',') : '',
          min_price: filters.activeFilters.price ? filters.min_price : 0,
          max_price: filters.activeFilters.price ? filters.max_price : 0,
          sector: filters.activeFilters.sector ? filters.sector.join(',') : '',
          sub_sector: filters.activeFilters.subSector ? filters.sub_sector.join(',') : '',
          asset_class: assetClassParam ?? ''
        }
      };

      // Backend handles text matching, filtering, and relevance ordering
      const response = await apiClient.post('/search', payload);
      setSearchResults((response.data ?? []).map((s: any) => mapStockResponse(s)));
    } catch (error) {
      console.error('Search failed:', error);
      setSearchError('Search failed. Please try again.');
      setSearchResults([]);
    } finally {
      setIsSearching(false);
    }
  };

  const handleSelectStock = async (stock: Stock) => {
    setSearchModalOpen(false);
    setSelectedStock(stock);
    setHoldingModalOpen(true);
    setModalChartData([]);

    if (stock.stock_id) {
      setSelectedStockId(stock.stock_id);
    } else {
      try {
        const stockDetails = await getStockBySymbol(stock.symbol);
        setSelectedStockId(stockDetails.stock_id);
      } catch (error) {
        console.error('Failed to fetch stock details:', error);
        setSelectedStockId(null);
      }
    }

    const history = await getStockPriceHistory(stock.symbol);
    setModalChartData(
      history.map((p) => ({
        label: new Date(p.date).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
        value: p.close,
      }))
    );
  };

  const handleBuyStock = async (stockId: number, quantity: number) => {
    try {
      await processTransaction(userId, stockId, 'buy', quantity);
      showToast(`Bought ${quantity} share${quantity === 1 ? '' : 's'}`, 'success');
      fetchPopular();
    } catch (error: any) {
      showToast(error.message || 'Purchase failed', 'error');
      throw error;
    }
  };

  const handleSellStock = async (stockId: number, quantity: number) => {
    try {
      await processTransaction(userId, stockId, 'sell', quantity);
      showToast(`Sold ${quantity} share${quantity === 1 ? '' : 's'}`, 'success');
      fetchPopular();
    } catch (error: any) {
      showToast(error.message || 'Sale failed', 'error');
      throw error;
    }
  };

  const handleToggleWatch = async (stock: Stock) => {
    const stockId = stock.stock_id;
    if (!stockId) return;

    try {
      if (watchedIds.has(stockId)) {
        await removeFromWatchlist(stockId);
        setWatchedIds((prev) => {
          const next = new Set(prev);
          next.delete(stockId);
          return next;
        });
        showToast(`${stock.symbol} removed from watchlist`, 'success');
      } else {
        await addToWatchlist(stockId);
        setWatchedIds((prev) => new Set(prev).add(stockId));
        showToast(`${stock.symbol} added to watchlist`, 'success');
      }
    } catch (error) {
      console.error('Failed to update watchlist', error);
      showToast('Failed to update watchlist', 'error');
    }
  };

  const withWatchState = useCallback(
    (stocks: Stock[]) =>
      stocks.map((s) => ({ ...s, isWatched: s.stock_id ? watchedIds.has(s.stock_id) : false })),
    [watchedIds]
  );

  const popularWithWatch = useMemo(() => withWatchState(popularStocks), [withWatchState, popularStocks]);
  const recommendedWithWatch = useMemo(() => withWatchState(recommendedStocks), [withWatchState, recommendedStocks]);
  const activeRisk = RISK_OPTIONS.find((o) => o.id === riskProfile) ?? RISK_OPTIONS[1];
  const activeHorizon = HORIZON_OPTIONS.find((o) => o.id === timeHorizon) ?? HORIZON_OPTIONS[1];

  return (
    <div className="dashboard">
      <TopNav />
      <main className="dashboard__content">
        <section className="dashboard__hero">
          <h1 className="dashboard__title">Search the Market</h1>
          <p className="dashboard__subtitle">
            Find real-time prices, trends, and market data across stocks, funds, bonds, and alternatives.
          </p>
          <SearchBar onSubmit={handleSearch} />
        </section>

        <div className="dashboard__asset-tabs" role="tablist" aria-label="Filter by asset class">
          {ASSET_CLASS_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={assetTab === tab.id}
              className={`dashboard__asset-tab ${
                assetTab === tab.id ? 'dashboard__asset-tab--active' : ''
              }`}
              onClick={() => setAssetTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <section className="dashboard__section--with-meta">
          {popularLoading ? (
            <p className="dashboard__meta">Loading popular {nounPlural}...</p>
          ) : popularError ? (
            <div className="dashboard__meta dashboard__meta--error">
              <span>{popularError}</span>{' '}
              <button type="button" className="dashboard__retry" onClick={fetchPopular}>
                Retry
              </button>
            </div>
          ) : popularStocks.length === 0 ? (
            <p className="dashboard__meta">No trading activity yet. Search {nounPlural} to make your first trade.</p>
          ) : (
            <StockSection
              title={`Popular ${nounTitle}`}
              noun={activeTab.noun}
              stocks={popularWithWatch}
              onSelectStock={handleSelectStock}
              onToggleWatch={handleToggleWatch}
            />
          )}
        </section>

        <section className="dashboard__section--with-meta">
          <div className="dashboard__picker-row">
            <div className="dashboard__risk-picker">
              <span className="dashboard__risk-label" id="risk-profile-label">
                Risk profile
              </span>
              <div className="dashboard__risk-options" role="radiogroup" aria-labelledby="risk-profile-label">
                {RISK_OPTIONS.map((option) => (
                  <button
                    key={option.id}
                    type="button"
                    role="radio"
                    aria-checked={riskProfile === option.id}
                    className={`dashboard__risk-option ${
                      riskProfile === option.id ? 'dashboard__risk-option--active' : ''
                    }`}
                    onClick={() => setRiskProfile(option.id)}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
              <p className="dashboard__risk-description">{activeRisk.description}</p>
            </div>
            <div className="dashboard__risk-picker">
              <span className="dashboard__risk-label" id="time-horizon-label">
                Time horizon
              </span>
              <div className="dashboard__risk-options" role="radiogroup" aria-labelledby="time-horizon-label">
                {HORIZON_OPTIONS.map((option) => (
                  <button
                    key={option.id}
                    type="button"
                    role="radio"
                    aria-checked={timeHorizon === option.id}
                    className={`dashboard__risk-option ${
                      timeHorizon === option.id ? 'dashboard__risk-option--active' : ''
                    }`}
                    onClick={() => setTimeHorizon(option.id)}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
              <p className="dashboard__risk-description">{activeHorizon.description}</p>
            </div>
          </div>
          {recommendedLoading ? (
            <p className="dashboard__meta">Loading recommended investments...</p>
          ) : recommendedError ? (
            <div className="dashboard__meta dashboard__meta--error">
              <span>{recommendedError}</span>{' '}
              <button type="button" className="dashboard__retry" onClick={fetchRecommendations}>
                Retry
              </button>
            </div>
          ) : (
            <StockSection
              title="Recommended Investments"
              noun="investment"
              stocks={recommendedWithWatch}
              onSelectStock={handleSelectStock}
              onToggleWatch={handleToggleWatch}
            />
          )}
        </section>

        <ModalContainer
          title="Search Results"
          isOpen={isSearchModalOpen}
          onClose={() => setSearchModalOpen(false)}
          stocks={searchResults}
          onSelectStock={handleSelectStock}
          isLoading={isSearching}
          error={searchError}
        >
        </ModalContainer>
      </main>

      <HoldingDetailModal
        holding={selectedStock ? holdingFromStock(selectedStock) : null}
        data={modalChartData}
        isOpen={isHoldingModalOpen}
        onClose={() => setHoldingModalOpen(false)}
        onBuy={handleBuyStock}
        onSell={handleSellStock}
        isInHoldings={false}
        currentPrice={selectedStock?.price}
        stockId={selectedStockId || undefined}
        sector={selectedStock?.sector}
        dayChange={selectedStock?.change}
        dayChangePercent={selectedStock?.changePercent}
        mlScore={selectedStock?.mlScore}
        isWatched={selectedStockId ? watchedIds.has(selectedStockId) : false}
        onToggleWatch={selectedStock ? () => handleToggleWatch({ ...selectedStock, stock_id: selectedStockId ?? selectedStock.stock_id }) : undefined}
      />
    </div>
  );
};

export default Dashboard;
