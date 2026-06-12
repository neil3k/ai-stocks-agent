'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import { apiClient } from '@/lib/api-client';
import { AUTO_REFRESH_INTERVAL_MS } from '@/lib/constants';
import type { Portfolio } from '@/types';

interface UsePortfolioResult {
  data: Portfolio | null;
  loading: boolean;
  error: string | null;
  refresh: () => void;
}

export function usePortfolio(): UsePortfolioResult {
  const [data, setData] = useState<Portfolio | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const portfolio = await apiClient.getPortfolio();
      setData(portfolio);
      setError(null);
    } catch (err) {
      // Retain last-loaded data on error
      setError(err instanceof Error ? err.message : 'Failed to fetch portfolio');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchData();
    intervalRef.current = setInterval(fetchData, AUTO_REFRESH_INTERVAL_MS);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [fetchData]);

  return { data, loading, error, refresh: fetchData };
}
