'use client';

import { useAgentActivity } from '@/hooks/useAgentActivity';
import { Navbar } from '@/components/shared/Navbar';
import { LoadingSpinner } from '@/components/shared/LoadingSpinner';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { RefreshButton } from '@/components/shared/RefreshButton';

export default function AgentActivityPage() {
  const { data, loading, error, refresh, loadMore, hasMore } = useAgentActivity();

  return (
    <div className="min-h-screen bg-gray-50">
      <Navbar />
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        <div className="mb-6 flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900">Agent Activity</h1>
          <RefreshButton onRefresh={refresh} loading={loading && data.length > 0} />
        </div>

        {error && <ErrorBanner message={error} onRetry={refresh} retrying={loading} />}

        {loading && data.length === 0 && <LoadingSpinner message="Loading activity log..." />}

        {!loading && data.length === 0 && (
          <p className="py-8 text-center text-sm text-gray-500">No agent activity recorded yet.</p>
        )}

        {/* Activity Log */}
        <div className="space-y-3">
          {data.map((activity) => (
            <div
              key={activity.run_id}
              className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm"
            >
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-2">
                  <span
                    className={`inline-flex h-2 w-2 rounded-full ${
                      activity.status === 'completed'
                        ? 'bg-green-500'
                        : activity.status === 'running'
                        ? 'bg-blue-500 animate-pulse'
                        : 'bg-red-500'
                    }`}
                    aria-label={`Status: ${activity.status}`}
                  />
                  <span className="text-sm font-medium text-gray-900">
                    {activity.trigger_type === 'scheduled' ? 'Scheduled' : 'Manual'} Run
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                      activity.status === 'completed'
                        ? 'bg-green-100 text-green-700'
                        : activity.status === 'running'
                        ? 'bg-blue-100 text-blue-700'
                        : 'bg-red-100 text-red-700'
                    }`}
                  >
                    {activity.status}
                  </span>
                </div>
                <span className="text-xs text-gray-500">
                  {new Date(activity.started_at).toLocaleString()}
                </span>
              </div>

              <div className="mt-2 grid grid-cols-1 gap-2 text-sm sm:grid-cols-3">
                <div>
                  <span className="text-gray-500">Tickers:</span>{' '}
                  <span className="font-medium">
                    {activity.tickers_analysed.length > 0
                      ? activity.tickers_analysed.join(', ')
                      : 'None'}
                  </span>
                </div>
                <div>
                  <span className="text-gray-500">Recommendations:</span>{' '}
                  <span className="font-medium">{activity.recommendations_generated}</span>
                </div>
                <div>
                  <span className="text-gray-500">Duration:</span>{' '}
                  <span className="font-medium">
                    {(activity.duration_ms / 1000).toFixed(1)}s
                  </span>
                </div>
              </div>

              {activity.errors.length > 0 && (
                <div className="mt-2 rounded-md bg-red-50 p-2">
                  <p className="text-xs font-medium text-red-700">Errors:</p>
                  <ul className="ml-3 list-disc text-xs text-red-600">
                    {activity.errors.map((err, i) => (
                      <li key={i}>
                        {err.ticker ? `[${err.ticker}] ` : ''}
                        {err.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Load More */}
        {hasMore && (
          <div className="mt-6 text-center">
            <button
              onClick={loadMore}
              disabled={loading}
              className="rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 disabled:opacity-50"
            >
              {loading ? 'Loading...' : 'Load More'}
            </button>
          </div>
        )}
      </main>
    </div>
  );
}
