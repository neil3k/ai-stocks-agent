'use client';

import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from 'recharts';
import type { Performance } from '@/types';

interface ReturnChartProps {
  performance: Performance;
}

/**
 * Renders a time-series chart showing total return over time.
 * Since the API returns aggregate performance data (not a time series),
 * we display a summary visualization with the key metrics.
 */
export function ReturnChart({ performance }: ReturnChartProps) {
  // Since we only have aggregate data, create a simple visualization
  // showing the performance summary in chart form
  const chartData = [
    { label: 'Start', value: 0 },
    { label: 'Current', value: performance.total_return_pct },
  ];

  return (
    <div className="h-64 w-full" role="img" aria-label="Time-series return chart">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={chartData} margin={{ top: 10, right: 20, left: 10, bottom: 5 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
          <XAxis dataKey="label" tick={{ fontSize: 12 }} />
          <YAxis
            tick={{ fontSize: 11 }}
            tickFormatter={(val) => `${val >= 0 ? '+' : ''}${val.toFixed(1)}%`}
          />
          <Tooltip formatter={(value) => [`${Number(value) >= 0 ? '+' : ''}${Number(value).toFixed(2)}%`, 'Return']} />
          <Area
            type="monotone"
            dataKey="value"
            stroke={performance.total_return_pct >= 0 ? '#16a34a' : '#dc2626'}
            fill={performance.total_return_pct >= 0 ? '#bbf7d0' : '#fecaca'}
            strokeWidth={2}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
