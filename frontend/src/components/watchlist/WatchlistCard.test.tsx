import { render, screen } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import { WatchlistCard } from './WatchlistCard';
import type { WatchlistTicker } from '@/hooks/useWatchlist';

describe('WatchlistCard', () => {
  const baseItem: WatchlistTicker = {
    ticker: 'MSFT',
    conviction_score: 75,
    criteria_met: ['market_cap', 'volume', 'price_movement'],
    ai_rationale:
      'MSFT was flagged due to its substantial market capitalisation exceeding the threshold. The stock has strong average daily volume of 22.5M shares.',
    added_at: '2024-01-15T08:05:00Z',
  };

  it('renders the ticker symbol', () => {
    render(<WatchlistCard item={baseItem} />);
    expect(screen.getByText('MSFT')).toBeInTheDocument();
  });

  it('renders the conviction score when present', () => {
    render(<WatchlistCard item={baseItem} />);
    expect(screen.getByText('Score: 75')).toBeInTheDocument();
  });

  it('does not render conviction score when undefined', () => {
    const item: WatchlistTicker = { ...baseItem, conviction_score: undefined };
    render(<WatchlistCard item={item} />);
    expect(screen.queryByText(/Score:/)).not.toBeInTheDocument();
  });

  it('renders criteria met badges', () => {
    render(<WatchlistCard item={baseItem} />);
    expect(screen.getByText('market_cap')).toBeInTheDocument();
    expect(screen.getByText('volume')).toBeInTheDocument();
    expect(screen.getByText('price_movement')).toBeInTheDocument();
  });

  it('renders the AI rationale section when ai_rationale is a non-null string', () => {
    render(<WatchlistCard item={baseItem} />);
    expect(screen.getByText('AI Rationale:')).toBeInTheDocument();
    expect(screen.getByText(baseItem.ai_rationale!)).toBeInTheDocument();
  });

  it('does not render AI rationale section when ai_rationale is null', () => {
    const item: WatchlistTicker = { ...baseItem, ai_rationale: null };
    render(<WatchlistCard item={item} />);
    expect(screen.queryByText('AI Rationale:')).not.toBeInTheDocument();
  });

  it('does not render AI rationale section when ai_rationale is undefined', () => {
    const item: WatchlistTicker = { ...baseItem, ai_rationale: undefined };
    render(<WatchlistCard item={item} />);
    expect(screen.queryByText('AI Rationale:')).not.toBeInTheDocument();
  });

  it('does not render AI rationale section when ai_rationale is empty string', () => {
    const item: WatchlistTicker = { ...baseItem, ai_rationale: '' };
    render(<WatchlistCard item={item} />);
    expect(screen.queryByText('AI Rationale:')).not.toBeInTheDocument();
  });

  it('renders the added date', () => {
    render(<WatchlistCard item={baseItem} />);
    // The date format depends on locale, so just check for "Added" text
    expect(screen.getByText(/Added/)).toBeInTheDocument();
  });
});
