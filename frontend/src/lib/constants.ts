// API configuration
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || 'https://api.example.com';

// Authentication
export const COGNITO_USER_POOL_ID = process.env.NEXT_PUBLIC_COGNITO_USER_POOL_ID || '';
export const COGNITO_CLIENT_ID = process.env.NEXT_PUBLIC_COGNITO_CLIENT_ID || '';
export const COGNITO_DOMAIN = process.env.NEXT_PUBLIC_COGNITO_DOMAIN || '';

// Data refresh intervals (milliseconds)
export const AUTO_REFRESH_INTERVAL_MS = 60_000; // 60 seconds

// Pagination defaults
export const DEFAULT_PAGE_SIZE = 20;
