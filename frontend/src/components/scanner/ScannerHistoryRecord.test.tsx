import { render, screen } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import { ScannerHistoryRecord } from './ScannerHistoryRecord';
import type { DiscoveryRecord } from '@/types';

describe('ScannerHistoryRecord', () => {
  const baseAdditionRecord: DiscoveryRecord = {
    record_id: 'rec-001',
    user_id: 'user-1',
    ticker: 'MSFT',
    action: 'added',
    timestamp: '2024-01-15T08:05:00Z',
    conviction_score: 75,
    criteria_met: ['market_cap', 'volume', 'price_movement'],
    ai_rationale:
      'MSFT was flagged due to its substantial market capitalisation of USD 3.1T. The stock has risen 8.3% over the past 10 days, triggering the price movement filter.',
  };

  const additionRecordWithoutRationale: DiscoveryRecord = {
    record_id: 'rec-002',
    user_id: 'user-1',
    ticker: 'AAPL',
    action: 'added',
    timestamp: '2024-01-15T09:00:00Z',
    conviction_score: 65,
    criteria_met: ['market_cap', 'volume'],
    ai_rationale: null,
  };

  const removalRecord: DiscoveryRecord = {
    record_id: 'rec-003',
    user_id: 'user-1',
    ticker: 'TSLA',
    action: 'removed',
    timestamp: '2024-01-14T15:02:00Z',
    conviction_score: 35,
    criteria_met: [],
    consecutive_count: 5,
    reason: 'auto-removal',
  };

  it('displays AI rationale for addition records with non-null rationale', () => {
    render(<ScannerHistoryRecord record={baseAdditionRecord} />);

    expect(screen.getByTestId('ai-rationale-section')).toBeInTheDocument();
    expect(screen.getByText('AI Screening Rationale')).toBeInTheDocument();
    expect(
      screen.getByText(/MSFT was flagged due to its substantial market capitalisation/)
    ).toBeInTheDocument();
  });

  it('displays criteria_met badges for addition records', () => {
    render(<ScannerHistoryRecord record={baseAdditionRecord} />);

    expect(screen.getByText('market_cap')).toBeInTheDocument();
    expect(screen.getByText('volume')).toBeInTheDocument();
    expect(screen.getByText('price_movement')).toBeInTheDocument();
  });

  it('does not show AI rationale section when ai_rationale is null', () => {
    render(<ScannerHistoryRecord record={additionRecordWithoutRationale} />);

    expect(screen.queryByTestId('ai-rationale-section')).not.toBeInTheDocument();
    expect(screen.queryByText('AI Screening Rationale')).not.toBeInTheDocument();
  });

  it('does not show AI rationale section for removal records', () => {
    render(<ScannerHistoryRecord record={removalRecord} />);

    expect(screen.queryByTestId('ai-rationale-section')).not.toBeInTheDocument();
    expect(screen.queryByText('AI Screening Rationale')).not.toBeInTheDocument();
  });

  it('displays ticker name and action badge correctly for additions', () => {
    render(<ScannerHistoryRecord record={baseAdditionRecord} />);

    expect(screen.getByText('MSFT')).toBeInTheDocument();
    expect(screen.getByText('Added')).toBeInTheDocument();
  });

  it('displays ticker name and action badge correctly for removals', () => {
    render(<ScannerHistoryRecord record={removalRecord} />);

    expect(screen.getByText('TSLA')).toBeInTheDocument();
    expect(screen.getByText('Removed')).toBeInTheDocument();
  });

  it('displays removal reason when present', () => {
    render(<ScannerHistoryRecord record={removalRecord} />);

    expect(screen.getByText('auto-removal')).toBeInTheDocument();
    expect(screen.getByText('(consecutive: 5)')).toBeInTheDocument();
  });

  it('does not show AI rationale section when ai_rationale is undefined', () => {
    const recordWithUndefinedRationale: DiscoveryRecord = {
      ...baseAdditionRecord,
      ai_rationale: undefined,
    };

    render(<ScannerHistoryRecord record={recordWithUndefinedRationale} />);

    expect(screen.queryByTestId('ai-rationale-section')).not.toBeInTheDocument();
  });
});
