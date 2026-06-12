import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi } from 'vitest';
import { ErrorBanner } from './ErrorBanner';

describe('ErrorBanner', () => {
  it('renders error message (Requirement 17.10)', () => {
    render(<ErrorBanner message="Failed to load portfolio data" />);

    expect(screen.getByText('Failed to load portfolio data')).toBeInTheDocument();
  });

  it('has role="alert" for accessibility', () => {
    render(<ErrorBanner message="Something went wrong" />);

    expect(screen.getByRole('alert')).toBeInTheDocument();
  });

  it('uses aria-live="polite" for screen reader announcements', () => {
    render(<ErrorBanner message="Error" />);

    const alert = screen.getByRole('alert');
    expect(alert).toHaveAttribute('aria-live', 'polite');
  });

  it('shows Retry button when onRetry is provided', () => {
    const onRetry = vi.fn();
    render(<ErrorBanner message="Network error" onRetry={onRetry} />);

    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });

  it('does not show Retry button when onRetry is not provided', () => {
    render(<ErrorBanner message="Network error" />);

    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('calls onRetry when Retry button is clicked', async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(<ErrorBanner message="Network error" onRetry={onRetry} />);

    await user.click(screen.getByRole('button', { name: 'Retry' }));

    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('shows "Retrying..." text and disables button when retrying', () => {
    const onRetry = vi.fn();
    render(<ErrorBanner message="Error" onRetry={onRetry} retrying={true} />);

    const button = screen.getByRole('button', { name: 'Retrying...' });
    expect(button).toBeDisabled();
  });

  it('button is enabled when not retrying', () => {
    const onRetry = vi.fn();
    render(<ErrorBanner message="Error" onRetry={onRetry} retrying={false} />);

    const button = screen.getByRole('button', { name: 'Retry' });
    expect(button).not.toBeDisabled();
  });
});
