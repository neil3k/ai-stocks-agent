import { render, screen, waitFor, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { AuthProvider } from './AuthProvider';
import { ProtectedRoute } from './ProtectedRoute';
import { useAuth } from '@/hooks/useAuth';
import * as auth from '@/lib/auth';

// Mock the auth module
vi.mock('@/lib/auth', () => ({
  setTokens: vi.fn(),
  clearTokens: vi.fn(),
  isAuthenticated: vi.fn(() => false),
  getLoginUrl: vi.fn((redirectUri: string) => `https://auth.example.com/login?redirect_uri=${redirectUri}`),
  getLogoutUrl: vi.fn((redirectUri: string) => `https://auth.example.com/logout?logout_uri=${redirectUri}`),
  refreshAccessToken: vi.fn(async () => false),
  getAccessToken: vi.fn(() => null),
}));

// Mock constants
vi.mock('@/lib/constants', () => ({
  COGNITO_USER_POOL_ID: 'test-pool-id',
  COGNITO_CLIENT_ID: 'test-client-id',
  COGNITO_DOMAIN: 'auth.example.com',
  API_BASE_URL: 'https://api.example.com',
}));

// Helper component to consume auth context
function AuthConsumer() {
  const { isAuthenticated, isLoading } = useAuth();
  return (
    <div>
      <span data-testid="loading">{String(isLoading)}</span>
      <span data-testid="authenticated">{String(isAuthenticated)}</span>
    </div>
  );
}

describe('AuthProvider', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // Mock window.location
    Object.defineProperty(window, 'location', {
      value: { origin: 'http://localhost:3000', href: '', search: '' },
      writable: true,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('starts in loading state and resolves to unauthenticated', async () => {
    vi.mocked(auth.refreshAccessToken).mockResolvedValue(false);
    vi.mocked(auth.isAuthenticated).mockReturnValue(false);

    render(
      <AuthProvider>
        <AuthConsumer />
      </AuthProvider>
    );

    // Eventually resolves to not loading, not authenticated
    await waitFor(() => {
      expect(screen.getByTestId('loading').textContent).toBe('false');
      expect(screen.getByTestId('authenticated').textContent).toBe('false');
    });
  });

  it('resolves to authenticated when refresh token succeeds', async () => {
    vi.mocked(auth.refreshAccessToken).mockResolvedValue(true);
    vi.mocked(auth.isAuthenticated).mockReturnValue(true);

    render(
      <AuthProvider>
        <AuthConsumer />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId('loading').textContent).toBe('false');
      expect(screen.getByTestId('authenticated').textContent).toBe('true');
    });
  });

  it('provides login function that redirects to Cognito Hosted UI', async () => {
    vi.mocked(auth.refreshAccessToken).mockResolvedValue(false);
    vi.mocked(auth.isAuthenticated).mockReturnValue(false);

    function LoginTrigger() {
      const { login, isLoading } = useAuth();
      return (
        <button onClick={login} disabled={isLoading}>
          Login
        </button>
      );
    }

    render(
      <AuthProvider>
        <LoginTrigger />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Login')).not.toBeDisabled();
    });

    await userEvent.click(screen.getByText('Login'));

    expect(window.location.href).toContain('https://auth.example.com/login');
  });

  it('provides logout function that clears tokens and redirects', async () => {
    vi.mocked(auth.refreshAccessToken).mockResolvedValue(true);
    vi.mocked(auth.isAuthenticated).mockReturnValue(true);

    function LogoutTrigger() {
      const { logout, isLoading } = useAuth();
      return (
        <button onClick={logout} disabled={isLoading}>
          Logout
        </button>
      );
    }

    render(
      <AuthProvider>
        <LogoutTrigger />
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Logout')).not.toBeDisabled();
    });

    await userEvent.click(screen.getByText('Logout'));

    expect(auth.clearTokens).toHaveBeenCalled();
    expect(window.location.href).toContain('https://auth.example.com/logout');
  });
});

describe('ProtectedRoute', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(window, 'location', {
      value: { origin: 'http://localhost:3000', href: '', search: '' },
      writable: true,
    });
  });

  it('shows loading state while auth is initializing', () => {
    // refreshAccessToken never resolves to keep loading state
    vi.mocked(auth.refreshAccessToken).mockReturnValue(new Promise(() => {}));

    render(
      <AuthProvider>
        <ProtectedRoute>
          <div>Protected Content</div>
        </ProtectedRoute>
      </AuthProvider>
    );

    expect(screen.getByText('Checking authentication...')).toBeInTheDocument();
    expect(screen.queryByText('Protected Content')).not.toBeInTheDocument();
  });

  it('shows children when user is authenticated', async () => {
    vi.mocked(auth.refreshAccessToken).mockResolvedValue(true);
    vi.mocked(auth.isAuthenticated).mockReturnValue(true);

    render(
      <AuthProvider>
        <ProtectedRoute>
          <div>Protected Content</div>
        </ProtectedRoute>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Protected Content')).toBeInTheDocument();
    });
  });

  it('redirects to login when user is not authenticated', async () => {
    vi.mocked(auth.refreshAccessToken).mockResolvedValue(false);
    vi.mocked(auth.isAuthenticated).mockReturnValue(false);

    render(
      <AuthProvider>
        <ProtectedRoute>
          <div>Protected Content</div>
        </ProtectedRoute>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Redirecting to login...')).toBeInTheDocument();
    });

    expect(screen.queryByText('Protected Content')).not.toBeInTheDocument();
    expect(window.location.href).toContain('https://auth.example.com/login');
  });
});
