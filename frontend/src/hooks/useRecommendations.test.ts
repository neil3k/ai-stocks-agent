import { renderHook, waitFor, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { useRecommendations } from './useRecommendations';
import type { Recommendation, RecommendationsResponse } from '@/types';

// Mock the api-client module
vi.mock('@/lib/api-client', () => ({
  apiClient: {
    getRecommendations: vi.fn(),
    approveRecommendation: vi.fn(),
    rejectRecommendation: vi.fn(),
  },
}));

// Mock constants
vi.mock('@/lib/constants', () => ({
  AUTO_REFRESH_INTERVAL_MS: 60_000,
}));

import { apiClient } from '@/lib/api-client';

const mockRecommendation: Recommendation = {
  recommendation_id: '01HX001',
  ticker: 'AAPL',
  action: 'BUY',
  conviction_score: 78,
  suggested_allocation_gbp: 3.5,
  quantity: 0.0201,
  holding_period_months: 18,
  thesis: 'Strong revenue growth driven by services segment.',
  risks: ['Valuation above sector median', 'China revenue exposure'],
  status: 'pending',
  created_at: '2024-01-15T08:05:00Z',
  expires_at: '2024-01-15T09:05:00Z',
};

const mockRecommendation2: Recommendation = {
  recommendation_id: '01HX002',
  ticker: 'VWRL.L',
  action: 'BUY',
  conviction_score: 82,
  suggested_allocation_gbp: 5.0,
  quantity: 0.0525,
  holding_period_months: 24,
  thesis: 'Global diversification at low cost.',
  risks: ['Currency risk', 'Geopolitical exposure'],
  status: 'pending',
  created_at: '2024-01-15T08:10:00Z',
  expires_at: '2024-01-15T09:10:00Z',
};

const mockResponse: RecommendationsResponse = {
  recommendations: [mockRecommendation, mockRecommendation2],
};

describe('useRecommendations', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('starts in loading state with empty data', async () => {
    let resolvePromise: (value: RecommendationsResponse) => void;
    vi.mocked(apiClient.getRecommendations).mockReturnValue(
      new Promise((resolve) => { resolvePromise = resolve; })
    );

    const { result } = renderHook(() => useRecommendations());

    expect(result.current.loading).toBe(true);
    expect(result.current.data).toEqual([]);
    expect(result.current.error).toBeNull();

    // Clean up
    await act(async () => {
      resolvePromise!(mockResponse);
    });
  });

  it('fetches recommendations on mount', async () => {
    vi.mocked(apiClient.getRecommendations).mockResolvedValue(mockResponse);

    const { result } = renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.data).toHaveLength(2);
    expect(result.current.data[0].ticker).toBe('AAPL');
    expect(result.current.error).toBeNull();
  });

  it('sets error state on fetch failure', async () => {
    vi.mocked(apiClient.getRecommendations).mockRejectedValue(
      new Error('Failed to fetch recommendations')
    );

    const { result } = renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.error).toBe('Failed to fetch recommendations');
  });

  it('approve performs optimistic update (Requirement 17.4)', async () => {
    vi.mocked(apiClient.getRecommendations).mockResolvedValue(mockResponse);
    vi.mocked(apiClient.approveRecommendation).mockResolvedValue({
      recommendation_id: '01HX001',
      status: 'approved',
      decision_at: '2024-01-15T08:30:00Z',
      order_status: 'submitted',
      entry_price: 185.5,
    });

    const { result } = renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(result.current.data).toHaveLength(2);
    });

    // Approve the first recommendation
    await act(async () => {
      await result.current.approve('01HX001');
    });

    // Status should be optimistically updated
    const approvedRec = result.current.data.find((r) => r.recommendation_id === '01HX001');
    expect(approvedRec?.status).toBe('approved');
    expect(apiClient.approveRecommendation).toHaveBeenCalledWith('01HX001');
  });

  it('approve reverts optimistic update on API failure', async () => {
    vi.mocked(apiClient.getRecommendations).mockResolvedValue(mockResponse);
    vi.mocked(apiClient.approveRecommendation).mockRejectedValue(new Error('Server error'));

    const { result } = renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(result.current.data).toHaveLength(2);
    });

    // Attempt approve — should throw
    await expect(
      act(async () => {
        await result.current.approve('01HX001');
      })
    ).rejects.toThrow('Server error');

    // Status should be reverted to pending
    const rec = result.current.data.find((r) => r.recommendation_id === '01HX001');
    expect(rec?.status).toBe('pending');
  });

  it('reject performs optimistic update (Requirement 17.4)', async () => {
    vi.mocked(apiClient.getRecommendations).mockResolvedValue(mockResponse);
    vi.mocked(apiClient.rejectRecommendation).mockResolvedValue({
      recommendation_id: '01HX001',
      status: 'rejected',
      decision_at: '2024-01-15T08:30:00Z',
    });

    const { result } = renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(result.current.data).toHaveLength(2);
    });

    await act(async () => {
      await result.current.reject('01HX001');
    });

    const rejectedRec = result.current.data.find((r) => r.recommendation_id === '01HX001');
    expect(rejectedRec?.status).toBe('rejected');
    expect(apiClient.rejectRecommendation).toHaveBeenCalledWith('01HX001');
  });

  it('reject reverts optimistic update on API failure', async () => {
    vi.mocked(apiClient.getRecommendations).mockResolvedValue(mockResponse);
    vi.mocked(apiClient.rejectRecommendation).mockRejectedValue(new Error('Network timeout'));

    const { result } = renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(result.current.data).toHaveLength(2);
    });

    await expect(
      act(async () => {
        await result.current.reject('01HX001');
      })
    ).rejects.toThrow('Network timeout');

    const rec = result.current.data.find((r) => r.recommendation_id === '01HX001');
    expect(rec?.status).toBe('pending');
  });

  it('auto-refreshes every 60 seconds (Requirement 17.8)', async () => {
    vi.mocked(apiClient.getRecommendations).mockResolvedValue(mockResponse);

    renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(apiClient.getRecommendations).toHaveBeenCalledTimes(1);
    });

    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });

    await waitFor(() => {
      expect(apiClient.getRecommendations).toHaveBeenCalledTimes(2);
    });
  });

  it('supports filter by status', async () => {
    vi.mocked(apiClient.getRecommendations).mockResolvedValue(mockResponse);

    const { result } = renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    // Change filter — triggers re-fetch
    await act(async () => {
      result.current.setFilterStatus('pending');
    });

    await waitFor(() => {
      expect(apiClient.getRecommendations).toHaveBeenCalledWith({ status: 'pending' });
    });
  });

  it('handles empty recommendations list', async () => {
    vi.mocked(apiClient.getRecommendations).mockResolvedValue({
      recommendations: [],
    });

    const { result } = renderHook(() => useRecommendations());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.data).toEqual([]);
    expect(result.current.error).toBeNull();
  });
});
