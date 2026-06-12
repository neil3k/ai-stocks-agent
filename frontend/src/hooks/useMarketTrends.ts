'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import { apiClient } from '@/lib/api-client';
import { AUTO_REFRESH_INTERVAL_MS } from '@/lib/constants';
import type { MarketTrends } from '@/types';

interface UseMarketTrendsResult {
  data: MarketTrends | null;
  loading: boolean;
  error: string | null;
  refresh: () => void;
  ticker: string;
  setTicker: (ticker: string) => void;
}

export function useMarketTrends(initialTicker: string = 'VWRL.L'): UseMarketTrendsResult {
  const [data, setData] = useState<MarketTrends | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ticker, setTicker] = useState(initialTicker);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchData = useCallback(async () => {
    if (!ticker) return;
    setLoading(true);
    try {
      const trends = await apiClient.getMarketTrends(ticker);
      setData(trends);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch market trends');
    } finally {
      setLoading(false);
    }
  }, [ticker]);

  useEffect(() => {
    fetchData();
    intervalRef.current = setInterval(fetchData, AUTO_REFRESH_INTERVAL_MS);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [fetchData]);

  return { data, loading, error, refresh: fetchData, ticker, setTicker };
}
