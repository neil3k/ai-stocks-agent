'use client';

import { usePerformance } from '@/hooks/usePerformance';
import { Navbar } from '@/components/shared/Navbar';
import { LoadingSpinner } from '@/components/shared/LoadingSpinner';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { RefreshButton } from '@/components/shared/RefreshButton';
import { ReturnChart } from '@/components/charts/ReturnChart';

export default function PerformancePage() {
  const { data, loading, error, refresh } = usePerformance();

  return (
    <div className="min-h-screen bg-gray-50">
      <Navbar />
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        <div className="mb-6 flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900">Performance History</h1>
          <RefreshButton onRefresh={refresh} loading={loading && !!data} />
        </div>

        {error && <ErrorBanner message={error} onRetry={refresh} retrying={loading} />}

        {loading && !data && <LoadingSpinner message="Loading performance data..." />}

        {data && (
          <div className="space-y-6">
            {/* Stats Cards */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
                <p className="text-sm font-medium text-gray-500">Total Return</p>
                <p
                  className={`mt-1 text-2xl font-semibold ${
                    data.total_return_pct >= 0 ? 'text-green-600' : 'text-red-600'
                  }`}
                >
                  {data.total_return_pct >= 0 ? '+' : ''}
                  {data.total_return_pct.toFixed(2)}%
                </p>
                <p className="text-sm text-gray-500">
                  £{data.total_return_gbp >= 0 ? '+' : ''}
                  {data.total_return_gbp.toFixed(2)}
                </p>
              </div>

              <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
                <p className="text-sm font-medium text-gray-500">Win Rate</p>
                <p className="mt-1 text-2xl font-semibold text-gray-900">
                  {data.win_rate_pct.toFixed(1)}%
                </p>
              </div>

              <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
                <p className="text-sm font-medium text-gray-500">Avg Holding Period</p>
                <p className="mt-1 text-2xl font-semibold text-gray-900">
                  {data.average_holding_days} days
                </p>
              </div>

              <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
                <p className="text-sm font-medium text-gray-500">Trades</p>
                <div className="mt-1 flex gap-3 text-sm">
                  <span className="text-green-600">{data.open_trades} open</span>
                  <span className="text-gray-600">{data.closed_trades} closed</span>
                  {data.stale_trades > 0 && (
                    <span className="text-yellow-600">{data.stale_trades} stale</span>
                  )}
                </div>
              </div>
            </div>

            {/* Return Chart */}
            <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
              <h2 className="mb-3 text-lg font-semibold text-gray-900">Return Over Time</h2>
              <ReturnChart performance={data} />
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
