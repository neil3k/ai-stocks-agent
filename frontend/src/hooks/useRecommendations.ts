'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import { apiClient } from '@/lib/api-client';
import { AUTO_REFRESH_INTERVAL_MS } from '@/lib/constants';
import type { Recommendation, RecommendationStatus } from '@/types';

interface UseRecommendationsResult {
  data: Recommendation[];
  loading: boolean;
  error: string | null;
  refresh: () => void;
  approve: (id: string) => Promise<void>;
  reject: (id: string) => Promise<void>;
  filterStatus: RecommendationStatus | 'all';
  setFilterStatus: (status: RecommendationStatus | 'all') => void;
}

export function useRecommendations(): UseRecommendationsResult {
  const [data, setData] = useState<Recommendation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filterStatus, setFilterStatus] = useState<RecommendationStatus | 'all'>('all');
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const params = filterStatus !== 'all' ? { status: filterStatus } : undefined;
      const response = await apiClient.getRecommendations(params);
      setData(response.recommendations);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch recommendations');
    } finally {
      setLoading(false);
    }
  }, [filterStatus]);

  useEffect(() => {
    fetchData();
    intervalRef.current = setInterval(fetchData, AUTO_REFRESH_INTERVAL_MS);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [fetchData]);

  const approve = useCallback(async (id: string) => {
    // Optimistic update
    setData((prev) =>
      prev.map((r) =>
        r.recommendation_id === id ? { ...r, status: 'approved' as const } : r
      )
    );
    try {
      await apiClient.approveRecommendation(id);
    } catch (err) {
      // Revert on failure
      setData((prev) =>
        prev.map((r) =>
          r.recommendation_id === id ? { ...r, status: 'pending' as const } : r
        )
      );
      throw err;
    }
  }, []);

  const reject = useCallback(async (id: string) => {
    // Optimistic update
    setData((prev) =>
      prev.map((r) =>
        r.recommendation_id === id ? { ...r, status: 'rejected' as const } : r
      )
    );
    try {
      await apiClient.rejectRecommendation(id);
    } catch (err) {
      // Revert on failure
      setData((prev) =>
        prev.map((r) =>
          r.recommendation_id === id ? { ...r, status: 'pending' as const } : r
        )
      );
      throw err;
    }
  }, []);

  return { data, loading, error, refresh: fetchData, approve, reject, filterStatus, setFilterStatus };
}
