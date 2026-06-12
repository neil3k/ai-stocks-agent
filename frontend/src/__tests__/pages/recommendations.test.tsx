import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import RecommendationsPage from '@/app/recommendations/page';
import type { Recommendation } from '@/types';

// Mock hooks and components
vi.mock('@/hooks/useRecommendations', () => ({
  useRecommendations: vi.fn(),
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
  usePathname: vi.fn(() => '/recommendations'),
}));

import { useRecommendations } from '@/hooks/useRecommendations';

const mockPendingRec: Recommendation = {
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

const mockApprovedRec: Recommendation = {
  ...mockPendingRec,
  recommendation_id: '01HX002',
  ticker: 'VWRL.L',
  status: 'approved',
  decision_at: '2024-01-15T08:30:00Z',
};

describe('RecommendationsPage', () => {
  const mockApprove = vi.fn();
  const mockReject = vi.fn();
  const mockRefresh = vi.fn();
  const mockSetFilterStatus = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders loading state', () => {
    vi.mocked(useRecommendations).mockReturnValue({
      data: [],
      loading: true,
      error: null,
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    expect(screen.getByText('Loading recommendations...')).toBeInTheDocument();
  });

  it('renders empty state', () => {
    vi.mocked(useRecommendations).mockReturnValue({
      data: [],
      loading: false,
      error: null,
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    expect(screen.getByText('No recommendations found.')).toBeInTheDocument();
  });

  it('renders pending recommendation with approve and reject buttons', () => {
    vi.mocked(useRecommendations).mockReturnValue({
      data: [mockPendingRec],
      loading: false,
      error: null,
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    expect(screen.getByText('AAPL')).toBeInTheDocument();
    expect(screen.getByText('BUY')).toBeInTheDocument();
    expect(screen.getByText('pending')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reject' })).toBeInTheDocument();
  });

  it('does not show approve/reject buttons for non-pending recommendations', () => {
    vi.mocked(useRecommendations).mockReturnValue({
      data: [mockApprovedRec],
      loading: false,
      error: null,
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reject' })).not.toBeInTheDocument();
  });

  it('calls approve when Approve button is clicked', async () => {
    const user = userEvent.setup();
    mockApprove.mockResolvedValue(undefined);

    vi.mocked(useRecommendations).mockReturnValue({
      data: [mockPendingRec],
      loading: false,
      error: null,
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    await user.click(screen.getByRole('button', { name: 'Approve' }));

    expect(mockApprove).toHaveBeenCalledWith('01HX001');
  });

  it('calls reject when Reject button is clicked', async () => {
    const user = userEvent.setup();
    mockReject.mockResolvedValue(undefined);

    vi.mocked(useRecommendations).mockReturnValue({
      data: [mockPendingRec],
      loading: false,
      error: null,
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    await user.click(screen.getByRole('button', { name: 'Reject' }));

    expect(mockReject).toHaveBeenCalledWith('01HX001');
  });

  it('displays recommendation details: conviction, allocation, risks', () => {
    vi.mocked(useRecommendations).mockReturnValue({
      data: [mockPendingRec],
      loading: false,
      error: null,
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    expect(screen.getByText('78/100')).toBeInTheDocument();
    expect(screen.getByText('£3.50')).toBeInTheDocument();
    expect(screen.getByText('Valuation above sector median')).toBeInTheDocument();
    expect(screen.getByText('China revenue exposure')).toBeInTheDocument();
    expect(screen.getByText('Strong revenue growth driven by services segment.')).toBeInTheDocument();
  });

  it('renders error state and retains data', () => {
    vi.mocked(useRecommendations).mockReturnValue({
      data: [mockPendingRec],
      loading: false,
      error: 'API error',
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    expect(screen.getByText('API error')).toBeInTheDocument();
    // Data still visible
    expect(screen.getByText('AAPL')).toBeInTheDocument();
  });

  it('displays action error when approve fails', async () => {
    const user = userEvent.setup();
    mockApprove.mockRejectedValue(new Error('Server error'));

    vi.mocked(useRecommendations).mockReturnValue({
      data: [mockPendingRec],
      loading: false,
      error: null,
      refresh: mockRefresh,
      approve: mockApprove,
      reject: mockReject,
      filterStatus: 'all',
      setFilterStatus: mockSetFilterStatus,
    });

    render(<RecommendationsPage />);

    await user.click(screen.getByRole('button', { name: 'Approve' }));

    expect(screen.getByText('Server error')).toBeInTheDocument();
  });
});
