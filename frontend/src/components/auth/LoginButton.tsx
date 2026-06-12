'use client';

import React from 'react';
import { useAuth } from '@/hooks/useAuth';

/**
 * Login/logout button that integrates with the AuthProvider.
 * Shows login button when unauthenticated, logout button when authenticated.
 */
export function LoginButton() {
  const { isAuthenticated, isLoading, login, logout } = useAuth();

  if (isLoading) {
    return (
      <button
        disabled
        className="rounded-md bg-gray-200 px-4 py-2 text-sm text-gray-400"
      >
        Loading...
      </button>
    );
  }

  if (isAuthenticated) {
    return (
      <button
        onClick={logout}
        className="rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 transition-colors"
      >
        Logout
      </button>
    );
  }

  return (
    <button
      onClick={login}
      className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 transition-colors"
    >
      Login
    </button>
  );
}
