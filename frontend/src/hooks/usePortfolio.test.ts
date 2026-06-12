import { renderHook, waitFor, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { usePortfolio } from './usePortfolio';
import type { Portfolio } from '@/types';

// Mock the api-client module
vi.mock('@/lib/api-client', () => ({
  apiClient: {
    getPortfolio: vi.fn(),
  },
}));

// Mock constants
vi.mock('@/lib/constants', () => ({
  AUTO_REFRESH_INTERVAL_MS: 60_000,
}));

import { apiClient } from '@/lib/api-client';

const mockPortfolio: Portfolio = {
  total_value: 10.5,
  available_cash: 5.25,
  overall_return_pct: 5.0,
  positions: [
    {
      ticker: 'VWRL.L',
      trading212_ticker: 'VWRL_EQ',
      quantity: 0.0512,
      average_cost: 4.85,
      current_price: 95.2,
      current_value: 4.87,
      unrealised_pnl: 0.02,
      unrealised_pnl_pct: 0.41,
    },
  ],
};

describe('usePortfolio', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('starts in loading state', async () => {
    let resolvePromise: (value: Portfolio) => void;
    vi.mocked(apiClient.getPortfolio).mockReturnValue(
      new Promise((resolve) => { resolvePromise = resolve; })
    );

    const { result } = renderHook(() => usePortfolio());

    expect(result.current.loading).toBe(true);
    expect(result.current.data).toBeNull();
    expect(result.current.error).toBeNull();

    // Clean up - resolve to avoid hanging
    await act(async () => {
      resolvePromise!(mockPortfolio);
    });
  });

  it('fetches portfolio data on mount and sets populated state', async () => {
    vi.mocked(apiClient.getPortfolio).mockResolvedValue(mockPortfolio);

    const { result } = renderHook(() => usePortfolio());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.data).toEqual(mockPortfolio);
    expect(result.current.error).toBeNull();
  });

  it('sets error state when API call fails', async () => {
    vi.mocked(apiClient.getPortfolio).mockRejectedValue(new Error('Network error'));

    const { result } = renderHook(() => usePortfolio());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.error).toBe('Network error');
  });

  it('retains last-loaded data when subsequent fetch fails (Requirement 17.10)', async () => {
    // First call succeeds
    vi.mocked(apiClient.getPortfolio)
      .mockResolvedValueOnce(mockPortfolio)
      .mockRejectedValueOnce(new Error('Server error'));

    const { result } = renderHook(() => usePortfolio());

    await waitFor(() => {
      expect(result.current.data).toEqual(mockPortfolio);
      expect(result.current.loading).toBe(false);
    });

    // Trigger auto-refresh interval
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });

    await waitFor(() => {
      expect(result.current.error).toBe('Server error');
    });

    // Data should be retained from first successful call
    expect(result.current.data).toEqual(mockPortfolio);
  });

  it('auto-refreshes every 60 seconds (Requirement 17.8)', async () => {
    vi.mocked(apiClient.getPortfolio).mockResolvedValue(mockPortfolio);

    renderHook(() => usePortfolio());

    await waitFor(() => {
      expect(apiClient.getPortfolio).toHaveBeenCalledTimes(1);
    });

    // Advance 60 seconds — should trigger second fetch
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });

    await waitFor(() => {
      expect(apiClient.getPortfolio).toHaveBeenCalledTimes(2);
    });

    // Advance another 60 seconds — third fetch
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });

    await waitFor(() => {
      expect(apiClient.getPortfolio).toHaveBeenCalledTimes(3);
    });
  });

  it('clears interval on unmount', async () => {
    vi.mocked(apiClient.getPortfolio).mockResolvedValue(mockPortfolio);

    const { unmount } = renderHook(() => usePortfolio());

    await waitFor(() => {
      expect(apiClient.getPortfolio).toHaveBeenCalledTimes(1);
    });

    unmount();

    // Advance time — should NOT trigger additional fetch
    await act(async () => {
      vi.advanceTimersByTime(120_000);
    });

    expect(apiClient.getPortfolio).toHaveBeenCalledTimes(1);
  });

  it('provides a manual refresh function', async () => {
    vi.mocked(apiClient.getPortfolio).mockResolvedValue(mockPortfolio);

    const { result } = renderHook(() => usePortfolio());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(apiClient.getPortfolio).toHaveBeenCalledTimes(1);

    // Call manual refresh
    await act(async () => {
      result.current.refresh();
    });

    await waitFor(() => {
      expect(apiClient.getPortfolio).toHaveBeenCalledTimes(2);
    });
  });

  it('handles empty positions array (empty state)', async () => {
    const emptyPortfolio: Portfolio = {
      total_value: 10.0,
      available_cash: 10.0,
      overall_return_pct: 0,
      positions: [],
    };
    vi.mocked(apiClient.getPortfolio).mockResolvedValue(emptyPortfolio);

    const { result } = renderHook(() => usePortfolio());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.data).toEqual(emptyPortfolio);
    expect(result.current.data!.positions).toHaveLength(0);
  });
});
