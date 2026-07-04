// Asset-class values mirror the backend pipeline enum
// (backend/data_pipeline/providers/base.py): equity, etf, bond, reit,
// commodity, crypto. The UI groups them into four tabs.

export type AssetClassTabId = 'all' | 'stocks' | 'funds' | 'bonds' | 'alternatives';

export type AssetClassTab = {
  id: AssetClassTabId;
  label: string;
  /** Comma-separated asset_class values for the API; empty = no filter. */
  apiValue: string;
  /** Singular lowercase noun for UI copy ("stock", "fund"); pluralize with +'s'. */
  noun: string;
};

export const ASSET_CLASS_TABS: AssetClassTab[] = [
  { id: 'all', label: 'All', apiValue: '', noun: 'asset' },
  { id: 'stocks', label: 'Stocks', apiValue: 'equity', noun: 'stock' },
  { id: 'funds', label: 'Funds', apiValue: 'etf', noun: 'fund' },
  { id: 'bonds', label: 'Bonds', apiValue: 'bond', noun: 'bond' },
  { id: 'alternatives', label: 'Alternatives', apiValue: 'reit,commodity,crypto', noun: 'alternative' },
];

const BADGE_LABELS: Record<string, string> = {
  equity: 'Stock',
  etf: 'Fund',
  bond: 'Bond',
  reit: 'REIT',
  commodity: 'Commodity',
  crypto: 'Crypto',
  forex: 'Forex',
  index: 'Index',
};

export const assetClassLabel = (assetClass?: string): string =>
  BADGE_LABELS[assetClass ?? 'equity'] ?? 'Stock';

export type AssetClassStats = {
  assetClass?: string;
  expenseRatio?: number | null;
  yieldPct?: number | null;
  duration?: number | null;
  category?: string | null;
};

/** Class-specific stat shown on cards: expense ratio for funds, yield +
 * duration for bond funds, category for alternatives. Null for equities. */
export const assetClassStat = (stock: AssetClassStats): string | null => {
  switch (stock.assetClass) {
    case 'etf':
      return stock.expenseRatio != null ? `Expense ratio ${stock.expenseRatio.toFixed(2)}%` : stock.category ?? null;
    case 'bond': {
      const parts = [];
      if (stock.yieldPct != null) parts.push(`Yield ${stock.yieldPct.toFixed(1)}%`);
      if (stock.duration != null) parts.push(`Duration ${stock.duration.toFixed(1)}y`);
      return parts.length ? parts.join(' · ') : stock.category ?? null;
    }
    case 'reit':
    case 'commodity':
    case 'crypto':
      return stock.category ?? null;
    default:
      return null;
  }
};
