'use client';

import { useWatchlist } from '@/hooks/useWatchlist';
import { Navbar } from '@/components/shared/Navbar';
import { LoadingSpinner } from '@/components/shared/LoadingSpinner';
import { ErrorBanner } from '@/components/shared/ErrorBanner';
import { RefreshButton } from '@/components/shared/RefreshButton';
import { WatchlistCard } from '@/components/watchlist/WatchlistCard';

export default function WatchlistPage() {
  const { data, loading, error, refresh } = useWatchlist();

  return (
    <div className="min-h-screen bg-gray-50">
      <Navbar />
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        <div className="mb-6 flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900">Scanner Watchlist</h1>
          <RefreshButton onRefresh={refresh} loading={loading && data.length > 0} />
        </div>

        {error && <ErrorBanner message={error} onRetry={refresh} retrying={loading} />}

        {loading && data.length === 0 && <LoadingSpinner message="Loading watchlist..." />}

        {!loading && data.length === 0 && (
          <p className="py-8 text-center text-sm text-gray-500">
            No tickers on the watchlist yet. The market scanner will add tickers that pass screening criteria.
          </p>
        )}

        <div className="space-y-4">
          {data.map((item) => (
            <WatchlistCard key={item.ticker} item={item} />
          ))}
        </div>
      </main>
    </div>
  );
}
