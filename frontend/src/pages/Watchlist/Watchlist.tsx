import React, { useCallback, useEffect, useMemo, useState } from 'react';
import TopNav from '../../components/layout/TopNav';
import StockSection from '../../components/layout/StockSection';
import type { StockCardProps } from '../../components/layout/StockCard';
import HoldingDetailModal from '../../components/portfolio/HoldingDetailModal';
import type { Holding } from '../../components/portfolio/HoldingsSection';
import type { PerformancePoint } from '../../components/portfolio/BalanceSection';
import { getWatchlist, removeFromWatchlist, WatchlistStock } from '../../services/watchlistService';
import { processTransaction, getStockPriceHistory } from '../../services/transactionService';
import { useAuth } from '../../contexts/AuthContext';
import { useToast } from '../../contexts/ToastContext';
import '../Dashboard/Dashboard.css';

type Stock = StockCardProps;

const mapWatchlistStock = (stock: WatchlistStock): Stock => ({
  stock_id: stock.stock_id,
  symbol: stock.symbol,
  company: stock.company,
  price: stock.price,
  sector: stock.sector || 'N/A',
  sub_sector: stock.sub_sector || 'N/A',
  assetClass: stock.asset_class ?? 'equity',
  expenseRatio: stock.expense_ratio ?? null,
  yieldPct: stock.yield_pct ?? null,
  duration: stock.duration ?? null,
  category: stock.category ?? null,
  change: stock.change ?? 0,
  changePercent: stock.change_pct ?? 0,
  isWatched: true,
});

const Watchlist: React.FC = () => {
  const { user } = useAuth();
  const { showToast } = useToast();

  const [stocks, setStocks] = useState<Stock[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedStock, setSelectedStock] = useState<Stock | null>(null);
  const [isModalOpen, setModalOpen] = useState(false);
  const [modalChartData, setModalChartData] = useState<PerformancePoint[]>([]);

  const userId = user?.id || 0;

  const fetchWatchlist = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getWatchlist();
      setStocks(data.map(mapWatchlistStock));
    } catch (err) {
      console.error('Failed to load watchlist', err);
      setError('Could not load your watchlist.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchWatchlist();
  }, [fetchWatchlist]);

  const handleRemove = async (stock: Stock) => {
    if (!stock.stock_id) return;
    try {
      await removeFromWatchlist(stock.stock_id);
      setStocks((prev) => prev.filter((s) => s.stock_id !== stock.stock_id));
      showToast(`${stock.symbol} removed from watchlist`, 'success');
    } catch (err) {
      console.error('Failed to remove from watchlist', err);
      showToast('Failed to update watchlist', 'error');
    }
  };

  const handleSelectStock = async (stock: Stock) => {
    setSelectedStock(stock);
    setModalOpen(true);
    setModalChartData([]);

    const history = await getStockPriceHistory(stock.symbol);
    setModalChartData(
      history.map((p) => ({
        label: new Date(p.date).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
        value: p.close,
        date: p.date,
      }))
    );
  };

  const handleBuyStock = async (stockId: number, quantity: number) => {
    try {
      await processTransaction(userId, stockId, 'buy', quantity);
      showToast(`Bought ${quantity} share${quantity === 1 ? '' : 's'}`, 'success');
    } catch (err: any) {
      showToast(err.message || 'Purchase failed', 'error');
      throw err;
    }
  };

  const selectedHolding = useMemo<Holding | null>(
    () =>
      selectedStock
        ? {
            symbol: selectedStock.symbol,
            company: selectedStock.company,
            shares: 0,
            value: 0,
            growthPercent: selectedStock.changePercent,
            stock_id: selectedStock.stock_id,
          }
        : null,
    [selectedStock]
  );

  return (
    <div className="dashboard">
      <TopNav />
      <main className="dashboard__content">
        <section className="dashboard__hero">
          <h1 className="dashboard__title">Watchlist</h1>
          <p className="dashboard__subtitle">
            Assets you are keeping an eye on. Click one to see its history or trade.
          </p>
        </section>

        <section className="dashboard__section--with-meta">
          {loading ? (
            <p className="dashboard__meta">Loading watchlist...</p>
          ) : error ? (
            <div className="dashboard__meta dashboard__meta--error">
              <span>{error}</span>{' '}
              <button type="button" className="dashboard__retry" onClick={fetchWatchlist}>
                Retry
              </button>
            </div>
          ) : stocks.length === 0 ? (
            <p className="dashboard__meta">
              Your watchlist is empty. Star an asset on the Dashboard to add it here.
            </p>
          ) : (
            <StockSection
              title="Watched Assets"
              noun="asset"
              stocks={stocks}
              onSelectStock={handleSelectStock}
              onToggleWatch={handleRemove}
            />
          )}
        </section>
      </main>

      <HoldingDetailModal
        holding={selectedHolding}
        data={modalChartData}
        isOpen={isModalOpen}
        onClose={() => setModalOpen(false)}
        onBuy={handleBuyStock}
        isInHoldings={false}
        currentPrice={selectedStock?.price}
        stockId={selectedStock?.stock_id}
        sector={selectedStock?.sector}
        dayChange={selectedStock?.change}
        dayChangePercent={selectedStock?.changePercent}
        isWatched={true}
        onToggleWatch={
          selectedStock
            ? () => {
                handleRemove(selectedStock);
                setModalOpen(false);
              }
            : undefined
        }
      />
    </div>
  );
};

export default Watchlist;
