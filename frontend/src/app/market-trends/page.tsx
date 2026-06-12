'use client';

import { useMarketTrends } from '@/hooks/useMarketTrends';
import { Navbar } from '@/components/shared/Navbar';
import { LoadingSpinner } from '@/components/shared/LoadingSpinner';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { RefreshButton } from '@/components/shared/RefreshButton';
import { PriceChart } from '@/components/charts/PriceChart';
import { RsiChart } from '@/components/charts/RsiChart';
import { SectorChart } from '@/components/charts/SectorChart';

export default function MarketTrendsPage() {
  const { data, loading, error, refresh, ticker, setTicker } = useMarketTrends('VWRL.L');

  return (
    <div className="min-h-screen bg-gray-50">
      <Navbar />
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <h1 className="text-2xl font-bold text-gray-900">Market Trends</h1>
          <div className="flex items-center gap-3">
            <label htmlFor="ticker-input" className="sr-only">
              Ticker
            </label>
            <input
              id="ticker-input"
              type="text"
              value={ticker}
              onChange={(e) => setTicker(e.target.value.toUpperCase())}
              placeholder="Enter ticker (e.g. AAPL)"
              className="rounded-md border border-gray-300 px-3 py-1.5 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
            />
            <RefreshButton onRefresh={refresh} loading={loading && !!data} />
          </div>
        </div>

        {error && <ErrorBanner message={error} onRetry={refresh} retrying={loading} />}

        {loading && !data && <LoadingSpinner message="Loading market data..." />}

        {data && (
          <div className="space-y-6">
            {/* Sector Performance */}
            <SectorChart sectorPerformance={data.sector_performance} />

            {/* Price Chart with MA50/MA200 */}
            <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
              <h2 className="mb-3 text-lg font-semibold text-gray-900">
                Price Chart — {data.ticker}
              </h2>
              <div className="space-y-2">
                <div className="flex items-center gap-4 text-xs text-gray-500">
                  <span className="flex items-center gap-1">
                    <span className="inline-block h-2 w-4 rounded bg-blue-500" /> Price
                  </span>
                  <span className="flex items-center gap-1">
                    <span className="inline-block h-2 w-4 rounded bg-orange-400" /> MA50
                  </span>
                  <span className="flex items-center gap-1">
                    <span className="inline-block h-2 w-4 rounded bg-purple-500" /> MA200
                  </span>
                </div>
                <PriceChart
                  priceHistory={data.price_history}
                  ma50={data.moving_averages.ma50}
                  ma200={data.moving_averages.ma200}
                  ticker={data.ticker}
                />
              </div>
            </div>

            {/* RSI Chart */}
            <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
              <h2 className="mb-3 text-lg font-semibold text-gray-900">RSI (14)</h2>
              <RsiChart data={data.rsi_14} />
              <div className="mt-2 flex items-center gap-4 text-xs text-gray-500">
                <span>Overbought: 70</span>
                <span>Oversold: 30</span>
                {data.rsi_14.length > 0 && (
                  <span className="font-medium">
                    Current: {data.rsi_14[data.rsi_14.length - 1].value.toFixed(1)}
                  </span>
                )}
              </div>
            </div>

            {/* Recent Price Data Summary */}
            <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
              <h2 className="mb-3 text-lg font-semibold text-gray-900">Recent Prices</h2>
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-gray-200 text-sm">
                  <thead className="bg-gray-50">
                    <tr>
                      <th className="px-3 py-2 text-left text-xs font-medium uppercase text-gray-500">
                        Date
                      </th>
                      <th className="px-3 py-2 text-right text-xs font-medium uppercase text-gray-500">
                        Open
                      </th>
                      <th className="px-3 py-2 text-right text-xs font-medium uppercase text-gray-500">
                        High
                      </th>
                      <th className="px-3 py-2 text-right text-xs font-medium uppercase text-gray-500">
                        Low
                      </th>
                      <th className="px-3 py-2 text-right text-xs font-medium uppercase text-gray-500">
                        Close
                      </th>
                      <th className="px-3 py-2 text-right text-xs font-medium uppercase text-gray-500">
                        Volume
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200">
                    {data.price_history.slice(-5).reverse().map((point) => (
                      <tr key={point.date} className="hover:bg-gray-50">
                        <td className="whitespace-nowrap px-3 py-2 text-gray-700">{point.date}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">
                          £{point.open.toFixed(2)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">
                          £{point.high.toFixed(2)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">
                          £{point.low.toFixed(2)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">
                          £{point.close.toFixed(2)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">
                          {point.volume.toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
