'use client';

import type { DiscoveryRecord } from '@/types';

interface ScannerHistoryRecordProps {
  record: DiscoveryRecord;
}

/**
 * Displays a single scanner discovery history record.
 * For addition records with a non-null ai_rationale, displays the AI explanation
 * alongside the criteria_met information.
 * Does not show an AI explanation section when ai_rationale is null.
 */
export function ScannerHistoryRecord({ record }: ScannerHistoryRecordProps) {
  const isAddition = record.action === 'added';

  return (
    <div
      className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm"
      data-testid={`scanner-record-${record.record_id}`}
    >
      {/* Header row */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex h-2 w-2 rounded-full ${
              isAddition ? 'bg-green-500' : 'bg-red-500'
            }`}
            aria-label={`Action: ${record.action}`}
          />
          <span className="text-sm font-medium text-gray-900">{record.ticker}</span>
          <span
            className={`rounded-full px-2 py-0.5 text-xs font-medium ${
              isAddition
                ? 'bg-green-100 text-green-700'
                : 'bg-red-100 text-red-700'
            }`}
          >
            {isAddition ? 'Added' : 'Removed'}
          </span>
        </div>
        <span className="text-xs text-gray-500">
          {new Date(record.timestamp).toLocaleString()}
        </span>
      </div>

      {/* Criteria met */}
      {isAddition && record.criteria_met.length > 0 && (
        <div className="mt-2">
          <span className="text-xs font-medium text-gray-500">Criteria Met:</span>
          <div className="mt-1 flex flex-wrap gap-1">
            {record.criteria_met.map((criterion) => (
              <span
                key={criterion}
                className="rounded-md bg-blue-50 px-2 py-0.5 text-xs text-blue-700"
              >
                {criterion}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* AI Rationale - only shown for addition records with non-null rationale */}
      {isAddition && record.ai_rationale != null && (
        <div className="mt-3 rounded-md bg-amber-50 p-3" data-testid="ai-rationale-section">
          <div className="flex items-start gap-2">
            <svg
              className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-600"
              fill="none"
              viewBox="0 0 24 24"
              strokeWidth={1.5}
              stroke="currentColor"
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M12 18v-5.25m0 0a6.01 6.01 0 0 0 1.5-.189m-1.5.189a6.01 6.01 0 0 1-1.5-.189m3.75 7.478a12.06 12.06 0 0 1-4.5 0m3.75 2.383a14.406 14.406 0 0 1-3 0M14.25 18v-.192c0-.983.658-1.823 1.508-2.316a7.5 7.5 0 1 0-7.517 0c.85.493 1.509 1.333 1.509 2.316V18"
              />
            </svg>
            <div>
              <p className="text-xs font-medium text-amber-800">AI Screening Rationale</p>
              <p className="mt-1 text-sm text-amber-900">{record.ai_rationale}</p>
            </div>
          </div>
        </div>
      )}

      {/* Removal info */}
      {!isAddition && record.reason && (
        <div className="mt-2 text-sm text-gray-600">
          <span className="text-xs font-medium text-gray-500">Reason:</span>{' '}
          {record.reason}
          {record.consecutive_count != null && (
            <span className="ml-2 text-xs text-gray-400">
              (consecutive: {record.consecutive_count})
            </span>
          )}
        </div>
      )}
    </div>
  );
}
