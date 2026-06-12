'use client';

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from 'recharts';
import type { PricePoint, MovingAveragePoint } from '@/types';

interface PriceChartProps {
  priceHistory: PricePoint[];
  ma50: MovingAveragePoint[];
  ma200: MovingAveragePoint[];
  ticker: string;
}

interface ChartDataPoint {
  date: string;
  close: number;
  ma50?: number;
  ma200?: number;
}

export function PriceChart({ priceHistory, ma50, ma200, ticker }: PriceChartProps) {
  // Merge price history with moving averages into a single dataset
  const ma50Map = new Map(ma50.map((p) => [p.date, p.value]));
  const ma200Map = new Map(ma200.map((p) => [p.date, p.value]));

  const chartData: ChartDataPoint[] = priceHistory.map((point) => ({
    date: point.date,
    close: point.close,
    ma50: ma50Map.get(point.date),
    ma200: ma200Map.get(point.date),
  }));

  if (chartData.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center rounded-md border border-dashed border-gray-300 bg-gray-50">
        <p className="text-sm text-gray-400">No price data available</p>
      </div>
    );
  }

  return (
    <div className="h-64 w-full" role="img" aria-label={`Price chart for ${ticker} with MA50 and MA200 overlays`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={chartData} margin={{ top: 5, right: 20, left: 10, bottom: 5 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
          <XAxis
            dataKey="date"
            tick={{ fontSize: 11 }}
            tickFormatter={(val) => {
              const d = new Date(val);
              return `${d.getMonth() + 1}/${d.getDate()}`;
            }}
            interval="preserveStartEnd"
          />
          <YAxis tick={{ fontSize: 11 }} domain={['auto', 'auto']} />
          <Tooltip
            labelFormatter={(label) => `Date: ${label}`}
            formatter={(value, name) => [
              `£${Number(value).toFixed(2)}`,
              name === 'close' ? 'Price' : String(name).toUpperCase(),
            ]}
          />
          <Legend />
          <Line
            type="monotone"
            dataKey="close"
            stroke="#3b82f6"
            strokeWidth={2}
            dot={false}
            name="Price"
          />
          <Line
            type="monotone"
            dataKey="ma50"
            stroke="#f97316"
            strokeWidth={1.5}
            dot={false}
            name="MA50"
            connectNulls
          />
          <Line
            type="monotone"
            dataKey="ma200"
            stroke="#8b5cf6"
            strokeWidth={1.5}
            dot={false}
            name="MA200"
            connectNulls
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
