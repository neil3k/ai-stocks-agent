import { COGNITO_USER_POOL_ID, COGNITO_CLIENT_ID, COGNITO_DOMAIN } from './constants';

/**
 * In-memory token storage (not localStorage) for security.
 * Tokens are lost on page refresh; refresh token flow re-authenticates silently.
 */
let accessToken: string | null = null;
let refreshToken: string | null = null;
let idToken: string | null = null;

export function getAccessToken(): string | null {
  return accessToken;
}

export function setTokens(tokens: {
  accessToken: string;
  refreshToken?: string;
  idToken?: string;
}): void {
  accessToken = tokens.accessToken;
  if (tokens.refreshToken) {
    refreshToken = tokens.refreshToken;
  }
  if (tokens.idToken) {
    idToken = tokens.idToken;
  }
}

export function clearTokens(): void {
  accessToken = null;
  refreshToken = null;
  idToken = null;
}

export function getRefreshToken(): string | null {
  return refreshToken;
}

export function isAuthenticated(): boolean {
  return accessToken !== null;
}

/**
 * Build the Cognito Hosted UI login URL.
 */
export function getLoginUrl(redirectUri: string): string {
  const params = new URLSearchParams({
    client_id: COGNITO_CLIENT_ID,
    response_type: 'code',
    scope: 'openid profile email',
    redirect_uri: redirectUri,
  });
  return `https://${COGNITO_DOMAIN}/login?${params.toString()}`;
}

/**
 * Build the Cognito logout URL.
 */
export function getLogoutUrl(redirectUri: string): string {
  const params = new URLSearchParams({
    client_id: COGNITO_CLIENT_ID,
    logout_uri: redirectUri,
  });
  return `https://${COGNITO_DOMAIN}/logout?${params.toString()}`;
}

/**
 * Refresh access token using the stored refresh token.
 * Returns true if refresh succeeded, false otherwise.
 */
export async function refreshAccessToken(): Promise<boolean> {
  if (!refreshToken) {
    return false;
  }

  try {
    const response = await fetch(`https://${COGNITO_DOMAIN}/oauth2/token`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
      },
      body: new URLSearchParams({
        grant_type: 'refresh_token',
        client_id: COGNITO_CLIENT_ID,
        refresh_token: refreshToken,
      }),
    });

    if (!response.ok) {
      clearTokens();
      return false;
    }

    const data = await response.json();
    accessToken = data.access_token;
    if (data.id_token) {
      idToken = data.id_token;
    }
    return true;
  } catch {
    clearTokens();
    return false;
  }
}
