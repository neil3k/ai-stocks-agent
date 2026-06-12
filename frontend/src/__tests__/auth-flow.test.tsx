import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { AuthProvider } from '@/components/auth/AuthProvider';
import { ProtectedRoute } from '@/components/auth/ProtectedRoute';
import { useAuth } from '@/hooks/useAuth';
import * as auth from '@/lib/auth';

vi.mock('@/lib/auth', () => ({
  setTokens: vi.fn(),
  clearTokens: vi.fn(),
  isAuthenticated: vi.fn(() => false),
  getLoginUrl: vi.fn((uri: string) => `https://auth.test.com/login?redirect_uri=${uri}`),
  getLogoutUrl: vi.fn((uri: string) => `https://auth.test.com/logout?logout_uri=${uri}`),
  refreshAccessToken: vi.fn(async () => false),
  getAccessToken: vi.fn(() => null),
}));

vi.mock('@/lib/constants', () => ({
  COGNITO_USER_POOL_ID: 'pool-id',
  COGNITO_CLIENT_ID: 'client-id',
  COGNITO_DOMAIN: 'auth.test.com',
}));

function TestConsumer() {
  const { isAuthenticated, isLoading, login, logout } = useAuth();
  return (
    <div>
      <span data-testid="loading">{String(isLoading)}</span>
      <span data-testid="authed">{String(isAuthenticated)}</span>
      <button onClick={login}>Login</button>
      <button onClick={logout}>Logout</button>
    </div>
  );
}

describe('Authentication Flow', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(window, 'location', {
      value: { origin: 'http://localhost:3000', href: '', search: '' },
      writable: true,
    });
  });

  describe('Initial load', () => {
    it('starts in loading state then resolves to unauthenticated', async () => {
      vi.mocked(auth.refreshAccessToken).mockResolvedValue(false);
      vi.mocked(auth.isAuthenticated).mockReturnValue(false);

      render(
        <AuthProvider>
          <TestConsumer />
        </AuthProvider>
      );

      await waitFor(() => {
        expect(screen.getByTestId('loading').textContent).toBe('false');
        expect(screen.getByTestId('authed').textContent).toBe('false');
      });
    });

    it('resolves to authenticated when refresh succeeds', async () => {
      vi.mocked(auth.refreshAccessToken).mockResolvedValue(true);
      vi.mocked(auth.isAuthenticated).mockReturnValue(true);

      render(
        <AuthProvider>
          <TestConsumer />
        </AuthProvider>
      );

      await waitFor(() => {
        expect(screen.getByTestId('authed').textContent).toBe('true');
      });
    });
  });

  describe('Login flow', () => {
    it('redirects to Cognito Hosted UI on login', async () => {
      vi.mocked(auth.refreshAccessToken).mockResolvedValue(false);
      vi.mocked(auth.isAuthenticated).mockReturnValue(false);

      render(
        <AuthProvider>
          <TestConsumer />
        </AuthProvider>
      );

      await waitFor(() => {
        expect(screen.getByTestId('loading').textContent).toBe('false');
      });

      await userEvent.click(screen.getByText('Login'));

      expect(window.location.href).toContain('https://auth.test.com/login');
    });
  });

  describe('Logout flow', () => {
    it('clears tokens and redirects on logout', async () => {
      vi.mocked(auth.refreshAccessToken).mockResolvedValue(true);
      vi.mocked(auth.isAuthenticated).mockReturnValue(true);

      render(
        <AuthProvider>
          <TestConsumer />
        </AuthProvider>
      );

      await waitFor(() => {
        expect(screen.getByTestId('authed').textContent).toBe('true');
      });

      await userEvent.click(screen.getByText('Logout'));

      expect(auth.clearTokens).toHaveBeenCalled();
      expect(window.location.href).toContain('https://auth.test.com/logout');
    });
  });

  describe('Token refresh', () => {
    it('handles callback code exchange', async () => {
      vi.mocked(auth.refreshAccessToken).mockResolvedValue(false);
      vi.mocked(auth.isAuthenticated).mockReturnValue(false);

      // Mock fetch for token exchange
      global.fetch = vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            access_token: 'new-access',
            refresh_token: 'new-refresh',
            id_token: 'new-id',
          }),
          { status: 200 }
        )
      );

      function CallbackConsumer() {
        const { handleCallback, isAuthenticated } = useAuth();
        return (
          <div>
            <span data-testid="authed">{String(isAuthenticated)}</span>
            <button onClick={() => handleCallback('auth-code-123')}>Exchange</button>
          </div>
        );
      }

      render(
        <AuthProvider>
          <CallbackConsumer />
        </AuthProvider>
      );

      await waitFor(() => {
        expect(screen.getByTestId('authed').textContent).toBe('false');
      });

      await userEvent.click(screen.getByText('Exchange'));

      await waitFor(() => {
        expect(auth.setTokens).toHaveBeenCalledWith({
          accessToken: 'new-access',
          refreshToken: 'new-refresh',
          idToken: 'new-id',
        });
      });
    });
  });

  describe('ProtectedRoute', () => {
    it('shows children when authenticated', async () => {
      vi.mocked(auth.refreshAccessToken).mockResolvedValue(true);
      vi.mocked(auth.isAuthenticated).mockReturnValue(true);

      render(
        <AuthProvider>
          <ProtectedRoute>
            <div>Secret Content</div>
          </ProtectedRoute>
        </AuthProvider>
      );

      await waitFor(() => {
        expect(screen.getByText('Secret Content')).toBeInTheDocument();
      });
    });

    it('redirects to login when unauthenticated', async () => {
      vi.mocked(auth.refreshAccessToken).mockResolvedValue(false);
      vi.mocked(auth.isAuthenticated).mockReturnValue(false);

      render(
        <AuthProvider>
          <ProtectedRoute>
            <div>Secret Content</div>
          </ProtectedRoute>
        </AuthProvider>
      );

      await waitFor(() => {
        expect(screen.getByText('Redirecting to login...')).toBeInTheDocument();
      });

      expect(screen.queryByText('Secret Content')).not.toBeInTheDocument();
      expect(window.location.href).toContain('https://auth.test.com/login');
    });

    it('shows loading spinner while auth is initializing', () => {
      vi.mocked(auth.refreshAccessToken).mockReturnValue(new Promise(() => {}));

      render(
        <AuthProvider>
          <ProtectedRoute>
            <div>Secret Content</div>
          </ProtectedRoute>
        </AuthProvider>
      );

      expect(screen.getByText('Checking authentication...')).toBeInTheDocument();
      expect(screen.queryByText('Secret Content')).not.toBeInTheDocument();
    });
  });
});
