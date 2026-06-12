'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import { apiClient } from '@/lib/api-client';
import { AUTO_REFRESH_INTERVAL_MS, DEFAULT_PAGE_SIZE } from '@/lib/constants';
import type { AgentActivity } from '@/types';

interface UseAgentActivityResult {
  data: AgentActivity[];
  loading: boolean;
  error: string | null;
  refresh: () => void;
  loadMore: () => void;
  hasMore: boolean;
}

export function useAgentActivity(): UseAgentActivityResult {
  const [data, setData] = useState<AgentActivity[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nextToken, setNextToken] = useState<string | undefined>(undefined);
  const [hasMore, setHasMore] = useState(false);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const response = await apiClient.getAgentActivity({ limit: DEFAULT_PAGE_SIZE });
      setData(response.activities);
      setNextToken(response.next_token);
      setHasMore(!!response.next_token);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch agent activity');
    } finally {
      setLoading(false);
    }
  }, []);

  const loadMore = useCallback(async () => {
    if (!nextToken) return;
    setLoading(true);
    try {
      const response = await apiClient.getAgentActivity({
        limit: DEFAULT_PAGE_SIZE,
        next_token: nextToken,
      });
      setData((prev) => [...prev, ...response.activities]);
      setNextToken(response.next_token);
      setHasMore(!!response.next_token);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load more activities');
    } finally {
      setLoading(false);
    }
  }, [nextToken]);

  useEffect(() => {
    fetchData();
    intervalRef.current = setInterval(fetchData, AUTO_REFRESH_INTERVAL_MS);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [fetchData]);

  return { data, loading, error, refresh: fetchData, loadMore, hasMore };
}
