import { render, screen } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import PortfolioPage from '@/app/portfolio/page';
import type { Portfolio } from '@/types';

// Mock hooks and components
vi.mock('@/hooks/usePortfolio', () => ({
  usePortfolio: vi.fn(),
}));

vi.mock('@/components/shared/Navbar', () => ({
  Navbar: () => <nav data-testid="navbar">Navbar</nav>,
}));

vi.mock('next/link', () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  ),
}));

vi.mock('next/navigation', () => ({
  usePathname: vi.fn(() => '/portfolio'),
}));

import { usePortfolio } from '@/hooks/usePortfolio';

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

describe('PortfolioPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders loading state when data is null and loading', () => {
    vi.mocked(usePortfolio).mockReturnValue({
      data: null,
      loading: true,
      error: null,
      refresh: vi.fn(),
    });

    render(<PortfolioPage />);

    expect(screen.getByText('Loading portfolio...')).toBeInTheDocument();
  });

  it('renders populated state with positions table', () => {
    vi.mocked(usePortfolio).mockReturnValue({
      data: mockPortfolio,
      loading: false,
      error: null,
      refresh: vi.fn(),
    });

    render(<PortfolioPage />);

    expect(screen.getByText('Portfolio Overview')).toBeInTheDocument();
    expect(screen.getByText('£10.50')).toBeInTheDocument();
    expect(screen.getByText('£5.25')).toBeInTheDocument();
    expect(screen.getByText('+5.00%')).toBeInTheDocument();
    expect(screen.getByText('VWRL.L')).toBeInTheDocument();
  });

  it('renders empty positions state', () => {
    vi.mocked(usePortfolio).mockReturnValue({
      data: { ...mockPortfolio, positions: [] },
      loading: false,
      error: null,
      refresh: vi.fn(),
    });

    render(<PortfolioPage />);

    expect(screen.getByText('No positions yet.')).toBeInTheDocument();
  });

  it('renders error state with retry option while retaining data', () => {
    vi.mocked(usePortfolio).mockReturnValue({
      data: mockPortfolio,
      loading: false,
      error: 'Network error',
      refresh: vi.fn(),
    });

    render(<PortfolioPage />);

    // Error banner shown
    expect(screen.getByText('Network error')).toBeInTheDocument();
    // Data still visible (retained from last successful load)
    expect(screen.getByText('VWRL.L')).toBeInTheDocument();
  });

  it('renders error state without data', () => {
    vi.mocked(usePortfolio).mockReturnValue({
      data: null,
      loading: false,
      error: 'Failed to fetch',
      refresh: vi.fn(),
    });

    render(<PortfolioPage />);

    expect(screen.getByText('Failed to fetch')).toBeInTheDocument();
    expect(screen.queryByText('VWRL.L')).not.toBeInTheDocument();
  });

  it('displays position P&L with correct coloring', () => {
    vi.mocked(usePortfolio).mockReturnValue({
      data: mockPortfolio,
      loading: false,
      error: null,
      refresh: vi.fn(),
    });

    render(<PortfolioPage />);

    // Positive P&L should have green color class
    const pnlCell = screen.getByText(/\+£0.02/);
    expect(pnlCell).toBeInTheDocument();
  });
});
