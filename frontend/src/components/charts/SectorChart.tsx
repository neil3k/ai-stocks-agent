'use client';

import type { SectorPerformance } from '@/types';

interface SectorChartProps {
  sectorPerformance: SectorPerformance;
}

/**
 * Displays sector performance information.
 */
export function SectorChart({ sectorPerformance }: SectorChartProps) {
  const isPositive = sectorPerformance.ytd_return_pct >= 0;

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
      <h2 className="text-sm font-medium text-gray-500">Sector Performance</h2>
      <p className="mt-1 text-lg font-semibold text-gray-900">
        {sectorPerformance.sector}
      </p>
      <p className={`text-sm font-medium ${isPositive ? 'text-green-600' : 'text-red-600'}`}>
        YTD: {isPositive ? '+' : ''}
        {sectorPerformance.ytd_return_pct.toFixed(2)}%
      </p>
    </div>
  );
}
