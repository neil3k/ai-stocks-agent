'use client';

import React, { createContext, useCallback, useEffect, useState } from 'react';
import {
  setTokens,
  clearTokens,
  isAuthenticated as checkAuth,
  getLoginUrl,
  getLogoutUrl,
  refreshAccessToken,
  getAccessToken,
} from '@/lib/auth';
import { COGNITO_CLIENT_ID, COGNITO_DOMAIN } from '@/lib/constants';

export interface AuthContextValue {
  isAuthenticated: boolean;
  isLoading: boolean;
  login: () => void;
  logout: () => void;
  handleCallback: (code: string) => Promise<boolean>;
}

export const AuthContext = createContext<AuthContextValue>({
  isAuthenticated: false,
  isLoading: true,
  login: () => {},
  logout: () => {},
  handleCallback: async () => false,
});

/**
 * Determines the redirect URI for Cognito OAuth flow.
 * Uses the current origin + /login path as the callback endpoint.
 */
function getRedirectUri(): string {
  if (typeof window === 'undefined') return '';
  return `${window.location.origin}/login`;
}

interface AuthProviderProps {
  children: React.ReactNode;
}

/**
 * AuthProvider wraps the application with Cognito authentication context.
 * - Tokens are stored in memory (via auth.ts), not localStorage.
 * - On mount, attempts a silent token refresh if a refresh token exists.
 * - Handles OAuth authorization code exchange after Cognito Hosted UI redirect.
 */
export function AuthProvider({ children }: AuthProviderProps) {
  const [isAuth, setIsAuth] = useState(false);
  const [isLoading, setIsLoading] = useState(true);

  // Attempt silent re-authentication on mount
  useEffect(() => {
    async function init() {
      // Try refreshing existing tokens
      const refreshed = await refreshAccessToken();
      setIsAuth(refreshed || checkAuth());
      setIsLoading(false);
    }
    init();
  }, []);

  // Set up periodic token refresh (every 50 minutes to stay ahead of 1h expiry)
  useEffect(() => {
    if (!isAuth) return;

    const intervalId = setInterval(async () => {
      const refreshed = await refreshAccessToken();
      if (!refreshed) {
        setIsAuth(false);
      }
    }, 50 * 60 * 1000); // 50 minutes

    return () => clearInterval(intervalId);
  }, [isAuth]);

  const login = useCallback(() => {
    const redirectUri = getRedirectUri();
    window.location.href = getLoginUrl(redirectUri);
  }, []);

  const logout = useCallback(() => {
    clearTokens();
    setIsAuth(false);
    const redirectUri = getRedirectUri();
    window.location.href = getLogoutUrl(redirectUri);
  }, []);

  /**
   * Exchange the authorization code from Cognito callback for tokens.
   * Returns true if token exchange succeeded.
   */
  const handleCallback = useCallback(async (code: string): Promise<boolean> => {
    const redirectUri = getRedirectUri();

    try {
      const response = await fetch(`https://${COGNITO_DOMAIN}/oauth2/token`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
        },
        body: new URLSearchParams({
          grant_type: 'authorization_code',
          client_id: COGNITO_CLIENT_ID,
          redirect_uri: redirectUri,
          code,
        }),
      });

      if (!response.ok) {
        return false;
      }

      const data = await response.json();
      setTokens({
        accessToken: data.access_token,
        refreshToken: data.refresh_token,
        idToken: data.id_token,
      });
      setIsAuth(true);
      return true;
    } catch {
      return false;
    }
  }, []);

  const value: AuthContextValue = {
    isAuthenticated: isAuth,
    isLoading,
    login,
    logout,
    handleCallback,
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}
