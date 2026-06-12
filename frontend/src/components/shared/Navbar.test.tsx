import { render, screen } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { Navbar } from './Navbar';

// Mock next/link
vi.mock('next/link', () => ({
  default: ({ children, href, ...props }: { children: React.ReactNode; href: string; [key: string]: unknown }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

// Mock next/navigation
vi.mock('next/navigation', () => ({
  usePathname: vi.fn(() => '/portfolio'),
}));

import { usePathname } from 'next/navigation';

describe('Navbar', () => {
  it('renders navigation with aria-label', () => {
    render(<Navbar />);

    expect(screen.getByRole('navigation', { name: 'Main navigation' })).toBeInTheDocument();
  });

  it('renders the brand link "AI Stocks"', () => {
    render(<Navbar />);

    const brandLink = screen.getByText('AI Stocks');
    expect(brandLink).toBeInTheDocument();
    expect(brandLink.closest('a')).toHaveAttribute('href', '/portfolio');
  });

  it('renders all navigation links', () => {
    render(<Navbar />);

    expect(screen.getByText('Portfolio')).toBeInTheDocument();
    expect(screen.getByText('Recommendations')).toBeInTheDocument();
    expect(screen.getByText('Market Trends')).toBeInTheDocument();
    expect(screen.getByText('Performance')).toBeInTheDocument();
    expect(screen.getByText('Agent Activity')).toBeInTheDocument();
  });

  it('links have correct href attributes', () => {
    render(<Navbar />);

    expect(screen.getByText('Portfolio').closest('a')).toHaveAttribute('href', '/portfolio');
    expect(screen.getByText('Recommendations').closest('a')).toHaveAttribute('href', '/recommendations');
    expect(screen.getByText('Market Trends').closest('a')).toHaveAttribute('href', '/market-trends');
    expect(screen.getByText('Performance').closest('a')).toHaveAttribute('href', '/performance');
    expect(screen.getByText('Agent Activity').closest('a')).toHaveAttribute('href', '/agent-activity');
  });

  it('marks active page link with aria-current="page"', () => {
    vi.mocked(usePathname).mockReturnValue('/portfolio');

    render(<Navbar />);

    const activeLink = screen.getByText('Portfolio').closest('a');
    expect(activeLink).toHaveAttribute('aria-current', 'page');
  });

  it('does not mark inactive links with aria-current', () => {
    vi.mocked(usePathname).mockReturnValue('/portfolio');

    render(<Navbar />);

    const inactiveLink = screen.getByText('Recommendations').closest('a');
    expect(inactiveLink).not.toHaveAttribute('aria-current');
  });

  it('highlights the correct active link when on a different page', () => {
    vi.mocked(usePathname).mockReturnValue('/recommendations');

    render(<Navbar />);

    const portfolioLink = screen.getByText('Portfolio').closest('a');
    expect(portfolioLink).not.toHaveAttribute('aria-current');

    const recsLink = screen.getByText('Recommendations').closest('a');
    expect(recsLink).toHaveAttribute('aria-current', 'page');
  });
});
