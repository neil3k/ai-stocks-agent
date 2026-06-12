'use client';

import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { apiClient } from '@/lib/api-client';
import { AUTO_REFRESH_INTERVAL_MS } from '@/lib/constants';
import type { DiscoveryRecord } from '@/types';

export interface WatchlistTicker {
  ticker: string;
  conviction_score?: number;
  criteria_met: string[];
  ai_rationale?: string | null;
  added_at: string;
}

interface UseWatchlistResult {
  data: WatchlistTicker[];
  loading: boolean;
  error: string | null;
  refresh: () => void;
}

/**
 * Fetches scanner history and computes the most recent addition record
 * for each ticker currently on the watchlist (i.e., added but not subsequently removed).
 */
export function useWatchlist(): UseWatchlistResult {
  const [records, setRecords] = useState<DiscoveryRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const response = await apiClient.getScannerHistory();
      setRecords(response.records);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch watchlist data');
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

  const watchlistTickers = useMemo(() => {
    return getWatchlistTickers(records);
  }, [records]);

  return { data: watchlistTickers, loading, error, refresh: fetchData };
}

/**
 * Derives the current watchlist from discovery records.
 * For each ticker, finds the most recent addition record that hasn't been
 * followed by a removal. Returns the ai_rationale from that latest addition.
 */
export function getWatchlistTickers(records: DiscoveryRecord[]): WatchlistTicker[] {
  // Sort records by timestamp descending (most recent first)
  const sorted = [...records].sort(
    (a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime()
  );

  const seen = new Set<string>();
  const watchlist: WatchlistTicker[] = [];

  for (const record of sorted) {
    if (seen.has(record.ticker)) continue;
    seen.add(record.ticker);

    // If the most recent record for this ticker is an addition, it's on the watchlist
    if (record.action === 'added') {
      watchlist.push({
        ticker: record.ticker,
        conviction_score: record.conviction_score,
        criteria_met: record.criteria_met,
        ai_rationale: record.ai_rationale,
        added_at: record.timestamp,
      });
    }
    // If most recent is 'removed', ticker is not on the watchlist — skip it
  }

  return watchlist;
}
