import { describe, it, expect } from 'vitest';
import { getWatchlistTickers } from './useWatchlist';
import type { DiscoveryRecord } from '@/types';

describe('getWatchlistTickers', () => {
  it('returns empty array for no records', () => {
    expect(getWatchlistTickers([])).toEqual([]);
  });

  it('returns a ticker when most recent record is an addition', () => {
    const records: DiscoveryRecord[] = [
      {
        record_id: '1',
        user_id: 'u1',
        ticker: 'MSFT',
        action: 'added',
        timestamp: '2024-01-15T08:05:00Z',
        conviction_score: 75,
        criteria_met: ['market_cap', 'volume'],
        ai_rationale: 'Strong market cap and volume.',
      },
    ];

    const result = getWatchlistTickers(records);
    expect(result).toHaveLength(1);
    expect(result[0].ticker).toBe('MSFT');
    expect(result[0].ai_rationale).toBe('Strong market cap and volume.');
    expect(result[0].conviction_score).toBe(75);
    expect(result[0].criteria_met).toEqual(['market_cap', 'volume']);
  });

  it('excludes ticker when most recent record is a removal', () => {
    const records: DiscoveryRecord[] = [
      {
        record_id: '1',
        user_id: 'u1',
        ticker: 'TSLA',
        action: 'added',
        timestamp: '2024-01-10T08:00:00Z',
        conviction_score: 60,
        criteria_met: ['volume'],
        ai_rationale: 'High volume.',
      },
      {
        record_id: '2',
        user_id: 'u1',
        ticker: 'TSLA',
        action: 'removed',
        timestamp: '2024-01-14T15:02:00Z',
        criteria_met: [],
        consecutive_count: 5,
        reason: 'auto-removal',
      },
    ];

    const result = getWatchlistTickers(records);
    expect(result).toHaveLength(0);
  });

  it('uses the most recent addition record for ai_rationale', () => {
    const records: DiscoveryRecord[] = [
      {
        record_id: '1',
        user_id: 'u1',
        ticker: 'AAPL',
        action: 'added',
        timestamp: '2024-01-05T08:00:00Z',
        conviction_score: 50,
        criteria_met: ['market_cap'],
        ai_rationale: 'First rationale.',
      },
      {
        record_id: '2',
        user_id: 'u1',
        ticker: 'AAPL',
        action: 'removed',
        timestamp: '2024-01-08T08:00:00Z',
        criteria_met: [],
        reason: 'auto-removal',
      },
      {
        record_id: '3',
        user_id: 'u1',
        ticker: 'AAPL',
        action: 'added',
        timestamp: '2024-01-12T08:00:00Z',
        conviction_score: 80,
        criteria_met: ['market_cap', 'volume'],
        ai_rationale: 'Latest rationale after re-add.',
      },
    ];

    const result = getWatchlistTickers(records);
    expect(result).toHaveLength(1);
    expect(result[0].ticker).toBe('AAPL');
    expect(result[0].ai_rationale).toBe('Latest rationale after re-add.');
    expect(result[0].conviction_score).toBe(80);
  });

  it('handles null ai_rationale gracefully', () => {
    const records: DiscoveryRecord[] = [
      {
        record_id: '1',
        user_id: 'u1',
        ticker: 'GOOG',
        action: 'added',
        timestamp: '2024-01-15T08:05:00Z',
        conviction_score: 65,
        criteria_met: ['price_movement'],
        ai_rationale: null,
      },
    ];

    const result = getWatchlistTickers(records);
    expect(result).toHaveLength(1);
    expect(result[0].ticker).toBe('GOOG');
    expect(result[0].ai_rationale).toBeNull();
  });

  it('handles multiple tickers correctly', () => {
    const records: DiscoveryRecord[] = [
      {
        record_id: '1',
        user_id: 'u1',
        ticker: 'MSFT',
        action: 'added',
        timestamp: '2024-01-15T08:00:00Z',
        conviction_score: 75,
        criteria_met: ['market_cap'],
        ai_rationale: 'MSFT rationale.',
      },
      {
        record_id: '2',
        user_id: 'u1',
        ticker: 'TSLA',
        action: 'removed',
        timestamp: '2024-01-14T15:00:00Z',
        criteria_met: [],
        reason: 'auto-removal',
      },
      {
        record_id: '3',
        user_id: 'u1',
        ticker: 'AAPL',
        action: 'added',
        timestamp: '2024-01-13T08:00:00Z',
        conviction_score: 60,
        criteria_met: ['volume'],
        ai_rationale: null,
      },
    ];

    const result = getWatchlistTickers(records);
    expect(result).toHaveLength(2);
    expect(result.map((r) => r.ticker).sort()).toEqual(['AAPL', 'MSFT']);
  });
});
