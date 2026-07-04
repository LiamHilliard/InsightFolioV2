import apiClient from './apiClient';

export interface WatchlistStock {
  stock_id: number;
  symbol: string;
  company: string;
  sector: string | null;
  sub_sector: string | null;
  country: string | null;
  price: number;
  asset_class?: string;
  expense_ratio?: number | null;
  yield_pct?: number | null;
  duration?: number | null;
  category?: string | null;
  change: number;
  change_pct: number;
}

export const getWatchlist = async (): Promise<WatchlistStock[]> => {
  const response = await apiClient.get('/watchlist');
  return response.data;
};

export const addToWatchlist = async (stockId: number): Promise<void> => {
  await apiClient.post('/watchlist', { stock_id: stockId });
};

export const removeFromWatchlist = async (stockId: number): Promise<void> => {
  await apiClient.delete(`/watchlist/${stockId}`);
};
