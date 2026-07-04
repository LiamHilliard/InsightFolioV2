import apiClient from './apiClient';

export interface TransactionRequest {
  email: string;
  symbol: string;
  txn_type: 'buy' | 'sell';
  qty: number;
  price?: number;
}

export interface ProcessTransactionRequest {
  user_id: number;
  stock_id: number;
  txn_type: 'buy' | 'sell';
  qty: number;
}

export interface Transaction {
  transaction_id: number;
  user_id: number;
  stock_id: number;
  transaction_type: string;
  quantity_transac: number;
  price_transac: number;
  transaction_date: string;
}

export interface Holding {
  holding_id: number;
  user_id: number;
  stock_id: number;
  quantity: number;
  symbol?: string;
  company?: string;
  price?: number;
  /** Matches the backend pipeline enum: equity, etf, bond, reit, commodity, crypto */
  asset_class?: string;
}

/**
 * Process a buy or sell transaction
 * Uses the backend's process_transaction endpoint which handles:
 * - Validation (funds, holdings, stock existence)
 * - Account balance updates
 * - Holdings updates
 * - Transaction recording
 */
export const processTransaction = async (
  userId: number,
  stockId: number,
  txnType: 'buy' | 'sell',
  quantity: number
): Promise<Transaction> => {
  try {
    const response = await apiClient.post('/transactions/execute', {
      stock_id: stockId,
      transaction_type: txnType,
      quantity: quantity
    });
    return response.data;
  } catch (error: any) {
    if (error.response?.data?.error) {
      throw new Error(error.response.data.error);
    }
    throw new Error('Transaction failed. Please try again.');
  }
};

/**
 * Add a transaction record (alternative method)
 */
export const addTransaction = async (
  email: string,
  symbol: string,
  txnType: 'buy' | 'sell',
  quantity: number,
  price: number
): Promise<Transaction> => {
  try {
    const response = await apiClient.post('/transactions/add', {
      email,
      symbol,
      txn_type: txnType,
      qty: quantity,
      price
    });
    return response.data;
  } catch (error: any) {
    if (error.response?.data?.error) {
      throw new Error(error.response.data.error);
    }
    throw new Error('Failed to add transaction.');
  }
};

/**
 * Get user's holdings from backend
 */
export const getUserHoldings = async (userId: number): Promise<Holding[]> => {
  try {
    const response = await apiClient.get(`/holdings/${userId}`);
    return response.data;
  } catch (error) {
    console.error('Failed to fetch holdings:', error);
    return [];
  }
};

export interface UserAccount {
  cashBalance: number;
  holdingsValue: number;
}

/**
 * Get user's account: cash balance and total value of held stocks
 */
export const getUserAccount = async (userId: number): Promise<UserAccount> => {
  try {
    const response = await apiClient.get(`/account/${userId}`);
    return {
      cashBalance: response.data.cash_balance ?? 0,
      holdingsValue: response.data.holdings_value ?? 0,
    };
  } catch (error: any) {
    console.error('Failed to fetch account:', error);
    // If account doesn't exist (404), return default balances
    if (error.response?.status === 404) {
      console.warn(`Account not found for user ${userId}, returning default balances`);
      return { cashBalance: 0, holdingsValue: 0 };
    }
    throw error;
  }
};

/**
 * Get stock details by symbol
 */
export const getStockBySymbol = async (symbol: string): Promise<any> => {
  try {
    const response = await apiClient.get(`/stocks/${symbol}`);
    return response.data;
  } catch (error) {
    console.error('Failed to fetch stock:', error);
    throw error;
  }
};

export interface TransactionHistoryItem {
  transaction_id: number;
  stock_symbol: string;
  stock_company: string;
  transaction_type: string;
  quantity: number;
  price: number;
  date: string;
}

export const getTransactionHistory = async (): Promise<TransactionHistoryItem[]> => {
  try {
    const response = await apiClient.get('/transactions');
    return response.data;
  } catch (error) {
    console.error('Failed to fetch transaction history:', error);
    return [];
  }
};

export const getStockPriceHistory = async (symbol: string): Promise<{ date: string; close: number }[]> => {
  try {
    const response = await apiClient.get(`/market-data/${symbol}/history`);
    return response.data;
  } catch (error) {
    console.error('Failed to fetch stock price history:', error);
    return [];
  }
};

export const getPortfolioHistory = async (userId: number): Promise<{ date: string; value: number }[]> => {
  try {
    const response = await apiClient.get(`/portfolio/history/${userId}`);
    return response.data;
  } catch (error) {
    console.error('Failed to fetch portfolio history:', error);
    return [];
  }
};

