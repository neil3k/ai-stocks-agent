import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { ApiRequestError } from '@/lib/api-client';

// Mock the auth module before importing api-client
vi.mock('@/lib/auth', () => ({
  getAccessToken: vi.fn(() => 'test-token'),
  refreshAccessToken: vi.fn(async () => false),
  clearTokens: vi.fn(),
}));

vi.mock('@/lib/constants', () => ({
  API_BASE_URL: 'https://api.example.com',
  COGNITO_USER_POOL_ID: '',
  COGNITO_CLIENT_ID: '',
  COGNITO_DOMAIN: '',
  AUTO_REFRESH_INTERVAL_MS: 60_000,
  DEFAULT_PAGE_SIZE: 20,
}));

import { apiClient } from '@/lib/api-client';
import { getAccessToken, refreshAccessToken, clearTokens } from '@/lib/auth';

describe('ApiClient', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    global.fetch = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  describe('JWT attachment', () => {
    it('attaches Bearer token to all requests', async () => {
      vi.mocked(getAccessToken).mockReturnValue('my-jwt-token');
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(JSON.stringify({ total_value: 10 }), { status: 200 })
      );

      await apiClient.getPortfolio();

      expect(global.fetch).toHaveBeenCalledWith(
        'https://api.example.com/portfolio',
        expect.objectContaining({
          headers: expect.objectContaining({
            Authorization: 'Bearer my-jwt-token',
          }),
        })
      );
    });

    it('sends request without Authorization when no token', async () => {
      vi.mocked(getAccessToken).mockReturnValue(null);
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(JSON.stringify({ total_value: 10 }), { status: 200 })
      );

      await apiClient.getPortfolio();

      const callArgs = vi.mocked(global.fetch).mock.calls[0];
      const headers = callArgs[1]?.headers as Record<string, string>;
      expect(headers.Authorization).toBeUndefined();
    });
  });

  describe('401 handling', () => {
    it('attempts token refresh on 401 response', async () => {
      vi.mocked(getAccessToken).mockReturnValue('expired-token');
      vi.mocked(refreshAccessToken).mockResolvedValue(true);
      vi.mocked(global.fetch)
        .mockResolvedValueOnce(new Response('', { status: 401 }))
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ total_value: 10 }), { status: 200 })
        );

      const result = await apiClient.getPortfolio();

      expect(refreshAccessToken).toHaveBeenCalled();
      expect(result.total_value).toBe(10);
    });

    it('clears tokens and throws when refresh fails', async () => {
      vi.mocked(getAccessToken).mockReturnValue('expired-token');
      vi.mocked(refreshAccessToken).mockResolvedValue(false);
      vi.mocked(global.fetch).mockResolvedValue(new Response('', { status: 401 }));

      await expect(apiClient.getPortfolio()).rejects.toThrow(ApiRequestError);
      expect(clearTokens).toHaveBeenCalled();
    });
  });

  describe('error handling', () => {
    it('throws ApiRequestError with status and message on 404', async () => {
      vi.mocked(getAccessToken).mockReturnValue('token');
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(JSON.stringify({ error: 'NOT_FOUND', message: 'Not found' }), {
          status: 404,
        })
      );

      try {
        await apiClient.getPortfolio();
        expect.fail('Should have thrown');
      } catch (err) {
        expect(err).toBeInstanceOf(ApiRequestError);
        expect((err as ApiRequestError).status).toBe(404);
        expect((err as ApiRequestError).apiError.error).toBe('NOT_FOUND');
      }
    });

    it('throws ApiRequestError on 500', async () => {
      vi.mocked(getAccessToken).mockReturnValue('token');
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(
          JSON.stringify({ error: 'INTERNAL_ERROR', message: 'Server error' }),
          { status: 500 }
        )
      );

      await expect(apiClient.getPortfolio()).rejects.toThrow(ApiRequestError);
    });

    it('throws ApiRequestError on 409 (ambiguous order)', async () => {
      vi.mocked(getAccessToken).mockReturnValue('token');
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(
          JSON.stringify({ error: 'ORDER_AMBIGUOUS', message: 'Ambiguous state' }),
          { status: 409 }
        )
      );

      try {
        await apiClient.approveRecommendation('test-id');
        expect.fail('Should have thrown');
      } catch (err) {
        expect(err).toBeInstanceOf(ApiRequestError);
        expect((err as ApiRequestError).status).toBe(409);
      }
    });

    it('handles non-JSON error responses gracefully', async () => {
      vi.mocked(getAccessToken).mockReturnValue('token');
      vi.mocked(global.fetch).mockResolvedValue(
        new Response('Gateway Timeout', { status: 504 })
      );

      try {
        await apiClient.getPortfolio();
        expect.fail('Should have thrown');
      } catch (err) {
        expect(err).toBeInstanceOf(ApiRequestError);
        expect((err as ApiRequestError).status).toBe(504);
      }
    });
  });

  describe('API methods', () => {
    beforeEach(() => {
      vi.mocked(getAccessToken).mockReturnValue('token');
    });

    it('getRecommendations passes query parameters', async () => {
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(JSON.stringify({ recommendations: [] }), { status: 200 })
      );

      await apiClient.getRecommendations({ status: 'pending', limit: 10 });

      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining('status=pending'),
        expect.anything()
      );
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining('limit=10'),
        expect.anything()
      );
    });

    it('approveRecommendation uses POST method', async () => {
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(JSON.stringify({ recommendation_id: '123', status: 'approved' }), {
          status: 200,
        })
      );

      await apiClient.approveRecommendation('123');

      expect(global.fetch).toHaveBeenCalledWith(
        'https://api.example.com/recommendations/123/approve',
        expect.objectContaining({ method: 'POST' })
      );
    });

    it('rejectRecommendation uses POST method', async () => {
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(JSON.stringify({ recommendation_id: '123', status: 'rejected' }), {
          status: 200,
        })
      );

      await apiClient.rejectRecommendation('123');

      expect(global.fetch).toHaveBeenCalledWith(
        'https://api.example.com/recommendations/123/reject',
        expect.objectContaining({ method: 'POST' })
      );
    });

    it('getMarketTrends encodes ticker in URL', async () => {
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(JSON.stringify({ ticker: 'VWRL.L' }), { status: 200 })
      );

      await apiClient.getMarketTrends('VWRL.L');

      expect(global.fetch).toHaveBeenCalledWith(
        'https://api.example.com/market-trends/VWRL.L',
        expect.anything()
      );
    });

    it('getAgentActivity passes pagination token', async () => {
      vi.mocked(global.fetch).mockResolvedValue(
        new Response(JSON.stringify({ activities: [] }), { status: 200 })
      );

      await apiClient.getAgentActivity({ next_token: 'abc123', limit: 5 });

      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining('next_token=abc123'),
        expect.anything()
      );
    });
  });
});
