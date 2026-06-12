import type { WatchlistTicker } from '@/hooks/useWatchlist';

interface WatchlistCardProps {
  item: WatchlistTicker;
}

/**
 * Displays a single ticker on the watchlist, including criteria met
 * and the AI-generated rationale when available.
 */
export function WatchlistCard({ item }: WatchlistCardProps) {
  return (
    <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <span className="text-lg font-semibold text-gray-900">{item.ticker}</span>
          {item.conviction_score != null && (
            <span className="inline-flex items-center rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-medium text-blue-700">
              Score: {item.conviction_score}
            </span>
          )}
        </div>
        <span className="text-xs text-gray-400">
          Added {new Date(item.added_at).toLocaleDateString()}
        </span>
      </div>

      {item.criteria_met.length > 0 && (
        <div className="mt-3">
          <p className="text-xs font-medium text-gray-500">Criteria Met:</p>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {item.criteria_met.map((criterion) => (
              <span
                key={criterion}
                className="inline-flex items-center rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600"
              >
                {criterion}
              </span>
            ))}
          </div>
        </div>
      )}

      {item.ai_rationale && (
        <div className="mt-3 rounded-md bg-blue-50 p-3">
          <p className="text-xs font-medium text-blue-800">AI Rationale:</p>
          <p className="mt-1 text-sm text-blue-900">{item.ai_rationale}</p>
        </div>
      )}
    </div>
  );
}
