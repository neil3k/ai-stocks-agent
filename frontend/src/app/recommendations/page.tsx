'use client';

import { useState } from 'react';
import { useRecommendations } from '@/hooks/useRecommendations';
import { Navbar } from '@/components/shared/Navbar';
import { LoadingSpinner } from '@/components/shared/LoadingSpinner';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { RefreshButton } from '@/components/shared/RefreshButton';
import type { RecommendationStatus } from '@/types';

const STATUS_TABS: { value: RecommendationStatus | 'all'; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'pending', label: 'Pending' },
  { value: 'approved', label: 'Approved' },
  { value: 'rejected', label: 'Rejected' },
  { value: 'expired', label: 'Expired' },
];

export default function RecommendationsPage() {
  const { data, loading, error, refresh, approve, reject, filterStatus, setFilterStatus } =
    useRecommendations();
  const [actionError, setActionError] = useState<string | null>(null);

  const handleApprove = async (id: string) => {
    setActionError(null);
    try {
      await approve(id);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to approve recommendation');
    }
  };

  const handleReject = async (id: string) => {
    setActionError(null);
    try {
      await reject(id);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to reject recommendation');
    }
  };

  return (
    <div className="min-h-screen bg-gray-50">
      <Navbar />
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        <div className="mb-6 flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900">Recommendations</h1>
          <RefreshButton onRefresh={refresh} loading={loading && data.length > 0} />
        </div>

        {error && <ErrorBanner message={error} onRetry={refresh} retrying={loading} />}
        {actionError && <ErrorBanner message={actionError} />}

        {/* Status Tabs */}
        <div className="mb-4 flex gap-1 overflow-x-auto border-b border-gray-200 pb-2">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab.value}
              onClick={() => setFilterStatus(tab.value)}
              className={`whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                filterStatus === tab.value
                  ? 'bg-blue-50 text-blue-700'
                  : 'text-gray-600 hover:bg-gray-100'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {loading && data.length === 0 && <LoadingSpinner message="Loading recommendations..." />}

        {!loading && data.length === 0 && (
          <p className="py-8 text-center text-sm text-gray-500">No recommendations found.</p>
        )}

        {/* Recommendations List */}
        <div className="space-y-4">
          {data.map((rec) => (
            <div
              key={rec.recommendation_id}
              className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm"
            >
              <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                <div className="flex-1 space-y-2">
                  <div className="flex items-center gap-3">
                    <span className="text-lg font-semibold text-gray-900">{rec.ticker}</span>
                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                        rec.action === 'BUY'
                          ? 'bg-green-100 text-green-700'
                          : rec.action === 'SELL'
                          ? 'bg-red-100 text-red-700'
                          : rec.action === 'HOLD'
                          ? 'bg-yellow-100 text-yellow-700'
                          : 'bg-gray-100 text-gray-700'
                      }`}
                    >
                      {rec.action}
                    </span>
                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                        rec.status === 'pending'
                          ? 'bg-blue-100 text-blue-700'
                          : rec.status === 'approved'
                          ? 'bg-green-100 text-green-700'
                          : rec.status === 'rejected'
                          ? 'bg-red-100 text-red-700'
                          : 'bg-gray-100 text-gray-700'
                      }`}
                    >
                      {rec.status}
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
                    <div>
                      <span className="text-gray-500">Conviction:</span>{' '}
                      <span className="font-medium">{rec.conviction_score}/100</span>
                    </div>
                    <div>
                      <span className="text-gray-500">Allocation:</span>{' '}
                      <span className="font-medium">£{rec.suggested_allocation_gbp.toFixed(2)}</span>
                    </div>
                    <div>
                      <span className="text-gray-500">Quantity:</span>{' '}
                      <span className="font-medium">{rec.quantity.toFixed(4)}</span>
                    </div>
                    <div>
                      <span className="text-gray-500">Holding:</span>{' '}
                      <span className="font-medium">{rec.holding_period_months}m</span>
                    </div>
                  </div>

                  <p className="text-sm text-gray-600">{rec.thesis}</p>

                  {rec.risks.length > 0 && (
                    <div className="mt-1">
                      <p className="text-xs font-medium text-gray-500">Risks:</p>
                      <ul className="ml-4 list-disc text-xs text-gray-600">
                        {rec.risks.map((risk, i) => (
                          <li key={i}>{risk}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>

                {rec.status === 'pending' && (
                  <div className="flex shrink-0 gap-2 sm:flex-col">
                    <button
                      onClick={() => handleApprove(rec.recommendation_id)}
                      className="rounded-md bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700"
                    >
                      Approve
                    </button>
                    <button
                      onClick={() => handleReject(rec.recommendation_id)}
                      className="rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700"
                    >
                      Reject
                    </button>
                  </div>
                )}
              </div>

              <div className="mt-2 text-xs text-gray-400">
                Created: {new Date(rec.created_at).toLocaleString()}
              </div>
            </div>
          ))}
        </div>
      </main>
    </div>
  );
}
