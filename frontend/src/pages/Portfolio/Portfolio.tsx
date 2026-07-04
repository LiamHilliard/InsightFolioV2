import React, { useCallback, useEffect, useMemo, useState } from 'react';
import TopNav from '../../components/layout/TopNav';
import BalanceSection, { PerformancePoint, TimeFilter } from '../../components/portfolio/BalanceSection';
import HoldingsSection, { Holding } from '../../components/portfolio/HoldingsSection';
import TransactionHistory from '../../components/portfolio/TransactionHistory';
import HoldingDetailModal from '../../components/portfolio/HoldingDetailModal';
import { getUserHoldings, processTransaction, getUserAccount, getPortfolioHistory, getTransactionHistory, getStockPriceHistory, TransactionHistoryItem } from '../../services/transactionService';
import { getWatchlist, addToWatchlist, removeFromWatchlist } from '../../services/watchlistService';
import { useAuth } from '../../contexts/AuthContext';
import { useToast } from '../../contexts/ToastContext';
import './Portfolio.css';

// Filter historical data to points on/after the cutoff for the selected range
const filterHistoricalData = (data: PerformancePoint[], filter: TimeFilter): PerformancePoint[] => {
  if (data.length === 0) return data;

  const now = new Date();
  let cutoffDate: Date;

  switch (filter) {
    case '3D':
      cutoffDate = new Date(now.getTime() - 3 * 24 * 60 * 60 * 1000);
      break;
    case '1W':
      cutoffDate = new Date(now.getTime() - 7 * 24 * 60 * 60 * 1000);
      break;
    case '1M':
      cutoffDate = new Date(now.getTime() - 30 * 24 * 60 * 60 * 1000);
      break;
    case 'YTD':
      cutoffDate = new Date(now.getFullYear(), 0, 1);
      break;
    default:
      return data;
  }

  return data.filter((point) => point.date && new Date(point.date) >= cutoffDate);
};

// Transform backend holdings into the frontend Holding shape
const transformHoldings = (holdingsData: any[]): Holding[] =>
  holdingsData.map((h: any) => {
    const quantity = h.quantity || 0;
    const currentPrice = h.stock_price || 0;
    const purchasePrice = h.purchase_price || currentPrice;

    const growthPercent = purchasePrice > 0
      ? ((currentPrice - purchasePrice) / purchasePrice) * 100
      : 0;

    return {
      symbol: h.stock_symbol || '',
      company: h.stock_company || h.stock_symbol || '',
      shares: quantity,
      value: currentPrice * quantity,
      growthPercent,
      stock_id: h.stock_id
    };
  });

const toChartPoint = (point: { date: string; value: number }): PerformancePoint => ({
  label: new Date(point.date).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
  value: point.value,
  date: point.date
});

const Portfolio: React.FC = () => {
  const { user } = useAuth();
  const { showToast } = useToast();

  const [holdings, setHoldings] = useState<Holding[]>([]);
  const [selectedHolding, setSelectedHolding] = useState<Holding | null>(null);
  const [isModalOpen, setModalOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [cashBalance, setCashBalance] = useState(0);
  const [holdingsValue, setHoldingsValue] = useState(0);
  const [portfolioHistory, setPortfolioHistory] = useState<PerformancePoint[]>([]);
  const [transactions, setTransactions] = useState<TransactionHistoryItem[]>([]);
  const [timeFilter, setTimeFilter] = useState<TimeFilter>('YTD');
  const [watchedIds, setWatchedIds] = useState<Set<number>>(new Set());

  const userId = user?.id || 0;

  const fetchPortfolioData = useCallback(async () => {
    const [holdingsData, account, history, txnData] = await Promise.all([
      getUserHoldings(userId),
      getUserAccount(userId),
      getPortfolioHistory(userId),
      getTransactionHistory()
    ]);

    setHoldings(transformHoldings(holdingsData));
    setCashBalance(account.cashBalance);
    setHoldingsValue(account.holdingsValue);
    setPortfolioHistory(history.map(toChartPoint));
    setTransactions(txnData);
  }, [userId]);

  useEffect(() => {
    if (userId === 0) return;

    const initialLoad = async () => {
      setLoading(true);
      setLoadError(null);
      try {
        await fetchPortfolioData();
      } catch (error) {
        console.error('Failed to load portfolio:', error);
        setLoadError('Could not load your portfolio.');
      } finally {
        setLoading(false);
      }
    };

    initialLoad();
    getWatchlist()
      .then((stocks) => setWatchedIds(new Set(stocks.map((s) => s.stock_id))))
      .catch((error) => console.error('Failed to load watchlist', error));
  }, [userId, fetchPortfolioData]);

  const refreshPortfolio = async () => {
    try {
      await fetchPortfolioData();
    } catch (error) {
      console.error('Failed to refresh portfolio:', error);
    }
  };

  const totalShares = useMemo(() => holdings.reduce((sum, h) => sum + h.shares, 0), [holdings]);

  // Filter performance data based on selected time filter
  const filteredPerformance = useMemo(
    () => filterHistoricalData(portfolioHistory, timeFilter),
    [portfolioHistory, timeFilter]
  );

  // Portfolio growth over the filtered time range
  const portfolioGrowth = useMemo(() => {
    if (filteredPerformance.length < 2) return 0;

    const startValue = filteredPerformance[0].value;
    const endValue = filteredPerformance[filteredPerformance.length - 1].value;

    if (startValue === 0) return 0;
    return ((endValue - startValue) / startValue) * 100;
  }, [filteredPerformance]);

  const [modalChartData, setModalChartData] = useState<PerformancePoint[]>([]);

  const handleSelectHolding = async (holding: Holding) => {
    setSelectedHolding(holding);
    setModalOpen(true);
    setModalChartData([]);

    const history = await getStockPriceHistory(holding.symbol);
    setModalChartData(history.map((p) => ({
      label: new Date(p.date).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
      value: p.close,
      date: p.date
    })));
  };

  const handleBuyStock = async (stockId: number, quantity: number) => {
    try {
      await processTransaction(userId, stockId, 'buy', quantity);
      showToast(`Bought ${quantity} share${quantity === 1 ? '' : 's'}`, 'success');
      await refreshPortfolio();
    } catch (error: any) {
      showToast(error.message || 'Purchase failed', 'error');
      throw error;
    }
  };

  const handleSellStock = async (stockId: number, quantity: number) => {
    try {
      await processTransaction(userId, stockId, 'sell', quantity);
      showToast(`Sold ${quantity} share${quantity === 1 ? '' : 's'}`, 'success');
      await refreshPortfolio();
    } catch (error: any) {
      showToast(error.message || 'Sale failed', 'error');
      throw error;
    }
  };

  const handleToggleWatch = async (stockId?: number, symbol?: string) => {
    if (!stockId) return;
    try {
      if (watchedIds.has(stockId)) {
        await removeFromWatchlist(stockId);
        setWatchedIds((prev) => {
          const next = new Set(prev);
          next.delete(stockId);
          return next;
        });
        showToast(`${symbol || 'Stock'} removed from watchlist`, 'success');
      } else {
        await addToWatchlist(stockId);
        setWatchedIds((prev) => new Set(prev).add(stockId));
        showToast(`${symbol || 'Stock'} added to watchlist`, 'success');
      }
    } catch (error) {
      console.error('Failed to update watchlist', error);
      showToast('Failed to update watchlist', 'error');
    }
  };

  return (
    <div className="portfolio">
      <TopNav />
      <main className="portfolio__content">
        {loading ? (
          <div style={{ textAlign: 'center', padding: '3rem', color: '#206f27' }}>
            <p>Loading portfolio...</p>
          </div>
        ) : loadError ? (
          <div style={{ textAlign: 'center', padding: '3rem', color: '#d64545' }}>
            <p>{loadError}</p>
            <button
              type="button"
              className="dashboard__retry"
              onClick={() => {
                setLoading(true);
                setLoadError(null);
                fetchPortfolioData()
                  .catch(() => setLoadError('Could not load your portfolio.'))
                  .finally(() => setLoading(false));
              }}
            >
              Retry
            </button>
          </div>
        ) : (
          <>
            <BalanceSection
              totalValue={holdingsValue}
              growthPercent={portfolioGrowth}
              holdingsCount={holdings.length}
              totalShares={totalShares}
              accountBalance={cashBalance}
              performance={filteredPerformance}
              onTimeFilterChange={setTimeFilter}
            />

            {holdings.length === 0 ? (
              <section className="portfolio__list-section">
                <h2 style={{ margin: 0 }}>Holdings</h2>
                <p style={{ color: 'rgba(33, 34, 39, 0.65)', padding: '1rem 0' }}>
                  No holdings yet. Search stocks on the Dashboard to make your first trade.
                </p>
              </section>
            ) : (
              <HoldingsSection holdings={holdings} onSelect={handleSelectHolding} />
            )}

            <TransactionHistory transactions={transactions} />
          </>
        )}
      </main>

      <HoldingDetailModal
        holding={selectedHolding}
        data={modalChartData}
        isOpen={isModalOpen}
        onClose={() => setModalOpen(false)}
        onBuy={handleBuyStock}
        onSell={handleSellStock}
        isInHoldings={true}
        currentPrice={selectedHolding ? selectedHolding.value / (selectedHolding.shares || 1) : 0}
        stockId={selectedHolding?.stock_id}
        isWatched={selectedHolding?.stock_id ? watchedIds.has(selectedHolding.stock_id) : false}
        onToggleWatch={
          selectedHolding
            ? () => handleToggleWatch(selectedHolding.stock_id, selectedHolding.symbol)
            : undefined
        }
      />
    </div>
  );
};

export default Portfolio;
