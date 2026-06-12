import { API_BASE_URL } from './constants';
import { getAccessToken, refreshAccessToken, clearTokens } from './auth';
import type {
  Portfolio,
  RecommendationsResponse,
  Performance,
  MarketTrends,
  AgentActivityResponse,
  ScannerHistoryResponse,
  ApproveResponse,
  RejectResponse,
  ApiError,
} from '@/types';

/**
 * Centralized API client with JWT attachment, error handling, and auto-refresh.
 */

class ApiClient {
  private baseUrl: string;

  constructor(baseUrl: string) {
    this.baseUrl = baseUrl;
  }

  private async request<T>(
    path: string,
    options: RequestInit = {}
  ): Promise<T> {
    const token = getAccessToken();
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      ...(options.headers as Record<string, string>),
    };

    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }

    const response = await fetch(`${this.baseUrl}${path}`, {
      ...options,
      headers,
    });

    // Handle 401: attempt token refresh then retry once
    if (response.status === 401) {
      const refreshed = await refreshAccessToken();
      if (refreshed) {
        const newToken = getAccessToken();
        headers['Authorization'] = `Bearer ${newToken}`;
        const retryResponse = await fetch(`${this.baseUrl}${path}`, {
          ...options,
          headers,
        });
        if (!retryResponse.ok) {
          const error = await retryResponse.json().catch(() => ({
            error: 'UNKNOWN',
            message: 'Request failed after token refresh',
          }));
          throw new ApiRequestError(retryResponse.status, error);
        }
        return retryResponse.json() as Promise<T>;
      } else {
        // Refresh failed — clear tokens, user must re-login
        clearTokens();
        throw new ApiRequestError(401, {
          error: 'UNAUTHORIZED',
          message: 'Session expired. Please log in again.',
        });
      }
    }

    if (!response.ok) {
      const error: ApiError = await response.json().catch(() => ({
        error: 'UNKNOWN',
        message: `Request failed with status ${response.status}`,
      }));
      throw new ApiRequestError(response.status, error);
    }

    return response.json() as Promise<T>;
  }

  // --- Portfolio ---

  async getPortfolio(): Promise<Portfolio> {
    return this.request<Portfolio>('/portfolio');
  }

  // --- Recommendations ---

  async getRecommendations(params?: {
    status?: string;
    limit?: number;
    next_token?: string;
  }): Promise<RecommendationsResponse> {
    const searchParams = new URLSearchParams();
    if (params?.status) searchParams.set('status', params.status);
    if (params?.limit) searchParams.set('limit', String(params.limit));
    if (params?.next_token) searchParams.set('next_token', params.next_token);

    const query = searchParams.toString();
    const path = query ? `/recommendations?${query}` : '/recommendations';
    return this.request<RecommendationsResponse>(path);
  }

  async approveRecommendation(id: string): Promise<ApproveResponse> {
    return this.request<ApproveResponse>(`/recommendations/${id}/approve`, {
      method: 'POST',
    });
  }

  async rejectRecommendation(id: string): Promise<RejectResponse> {
    return this.request<RejectResponse>(`/recommendations/${id}/reject`, {
      method: 'POST',
    });
  }

  // --- Performance ---

  async getPerformance(): Promise<Performance> {
    return this.request<Performance>('/performance');
  }

  // --- Market Trends ---

  async getMarketTrends(ticker: string): Promise<MarketTrends> {
    return this.request<MarketTrends>(`/market-trends/${encodeURIComponent(ticker)}`);
  }

  // --- Agent Activity ---

  async getAgentActivity(params?: {
    limit?: number;
    next_token?: string;
  }): Promise<AgentActivityResponse> {
    const searchParams = new URLSearchParams();
    if (params?.limit) searchParams.set('limit', String(params.limit));
    if (params?.next_token) searchParams.set('next_token', params.next_token);

    const query = searchParams.toString();
    const path = query ? `/agent-activity?${query}` : '/agent-activity';
    return this.request<AgentActivityResponse>(path);
  }

  // --- Scanner History ---

  async getScannerHistory(params?: {
    limit?: number;
    next_token?: string;
  }): Promise<ScannerHistoryResponse> {
    const searchParams = new URLSearchParams();
    if (params?.limit) searchParams.set('limit', String(params.limit));
    if (params?.next_token) searchParams.set('next_token', params.next_token);

    const query = searchParams.toString();
    const path = query ? `/scanner/history?${query}` : '/scanner/history';
    return this.request<ScannerHistoryResponse>(path);
  }
}

/**
 * Custom error class for API request failures.
 */
export class ApiRequestError extends Error {
  public status: number;
  public apiError: ApiError;

  constructor(status: number, apiError: ApiError) {
    super(apiError.message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.apiError = apiError;
  }
}

// Export singleton instance
export const apiClient = new ApiClient(API_BASE_URL);
