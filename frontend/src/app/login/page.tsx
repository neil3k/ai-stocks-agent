'use client';

import { useEffect, useState } from 'react';
import { useAuth } from '@/hooks/useAuth';

/**
 * Login page that handles the Cognito OAuth callback.
 * When the page loads with an authorization code in the URL, it exchanges
 * the code for tokens. Otherwise, it offers a login button.
 */
export default function LoginPage() {
  const { isAuthenticated, isLoading, login, handleCallback } = useAuth();
  const [error, setError] = useState<string | null>(null);
  const [processing, setProcessing] = useState(false);

  useEffect(() => {
    // Check for authorization code in URL (Cognito callback)
    const params = new URLSearchParams(window.location.search);
    const code = params.get('code');
    const errorParam = params.get('error');

    if (errorParam) {
      setError(`Authentication failed: ${params.get('error_description') || errorParam}`);
      return;
    }

    if (code && !isAuthenticated && !processing) {
      setProcessing(true);
      handleCallback(code).then((success) => {
        if (success) {
          // Clean up URL and redirect to portfolio
          window.history.replaceState({}, '', '/login');
          window.location.href = '/portfolio';
        } else {
          setError('Failed to exchange authorization code. Please try again.');
          setProcessing(false);
        }
      });
    }
  }, [isAuthenticated, handleCallback, processing]);

  // If already authenticated, redirect to portfolio
  useEffect(() => {
    if (isAuthenticated && !processing) {
      window.location.href = '/portfolio';
    }
  }, [isAuthenticated, processing]);

  if (isLoading || processing) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="flex flex-col items-center gap-4">
          <div className="h-8 w-8 animate-spin rounded-full border-4 border-gray-300 border-t-blue-600" />
          <p className="text-sm text-gray-500">
            {processing ? 'Completing login...' : 'Loading...'}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gray-50">
      <div className="w-full max-w-sm rounded-lg bg-white p-8 shadow-md">
        <h1 className="mb-2 text-center text-2xl font-bold text-gray-900">
          AI Stock Trading Agent
        </h1>
        <p className="mb-6 text-center text-sm text-gray-500">
          Sign in to manage your portfolio
        </p>

        {error && (
          <div className="mb-4 rounded-md bg-red-50 p-3 text-sm text-red-700">
            {error}
          </div>
        )}

        <button
          onClick={login}
          className="w-full rounded-md bg-blue-600 px-4 py-3 text-sm font-medium text-white hover:bg-blue-700 transition-colors"
        >
          Sign in with Cognito
        </button>
      </div>
    </div>
  );
}
