'use client';

import { usePortfolio } from '@/hooks/usePortfolio';
import { Navbar } from '@/components/shared/Navbar';
import { LoadingSpinner } from '@/components/shared/LoadingSpinner';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { RefreshButton } from '@/components/shared/RefreshButton';

export default function PortfolioPage() {
  const { data, loading, error, refresh } = usePortfolio();

  return (
    <div className="min-h-screen bg-gray-50">
      <Navbar />
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        <div className="mb-6 flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900">Portfolio Overview</h1>
          <RefreshButton onRefresh={refresh} loading={loading && !!data} />
        </div>

        {error && <ErrorBanner message={error} onRetry={refresh} retrying={loading} />}

        {loading && !data && <LoadingSpinner message="Loading portfolio..." />}

        {data && (
          <>
            {/* Summary Cards */}
            <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
                <p className="text-sm font-medium text-gray-500">Total Portfolio Value</p>
                <p className="mt-1 text-2xl font-semibold text-gray-900">
                  £{data.total_value.toFixed(2)}
                </p>
              </div>
              <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
                <p className="text-sm font-medium text-gray-500">Available Cash</p>
                <p className="mt-1 text-2xl font-semibold text-gray-900">
                  £{data.available_cash.toFixed(2)}
                </p>
              </div>
              <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
                <p className="text-sm font-medium text-gray-500">Overall Return</p>
                <p
                  className={`mt-1 text-2xl font-semibold ${
                    data.overall_return_pct >= 0 ? 'text-green-600' : 'text-red-600'
                  }`}
                >
                  {data.overall_return_pct >= 0 ? '+' : ''}
                  {data.overall_return_pct.toFixed(2)}%
                </p>
              </div>
            </div>

            {/* Positions Table */}
            <div className="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-gray-200">
                  <thead className="bg-gray-50">
                    <tr>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-gray-500">
                        Ticker
                      </th>
                      <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-500">
                        Quantity
                      </th>
                      <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-500">
                        Current Price
                      </th>
                      <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-500">
                        Value
                      </th>
                      <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-500">
                        P&L
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 bg-white">
                    {data.positions.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-4 py-8 text-center text-sm text-gray-500">
                          No positions yet.
                        </td>
                      </tr>
                    ) : (
                      data.positions.map((position) => (
                        <tr key={position.ticker} className="hover:bg-gray-50">
                          <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900">
                            {position.ticker}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-700">
                            {position.quantity.toFixed(4)}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-700">
                            £{position.current_price.toFixed(2)}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-700">
                            £{position.current_value.toFixed(2)}
                          </td>
                          <td
                            className={`whitespace-nowrap px-4 py-3 text-right text-sm font-medium ${
                              position.unrealised_pnl >= 0 ? 'text-green-600' : 'text-red-600'
                            }`}
                          >
                            {position.unrealised_pnl >= 0 ? '+' : ''}
                            £{position.unrealised_pnl.toFixed(2)} (
                            {position.unrealised_pnl_pct >= 0 ? '+' : ''}
                            {position.unrealised_pnl_pct.toFixed(2)}%)
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
