'use client';

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
  ResponsiveContainer,
} from 'recharts';
import type { RsiPoint } from '@/types';

interface RsiChartProps {
  data: RsiPoint[];
}

export function RsiChart({ data }: RsiChartProps) {
  if (data.length === 0) {
    return (
      <div className="flex h-40 items-center justify-center rounded-md border border-dashed border-gray-300 bg-gray-50">
        <p className="text-sm text-gray-400">No RSI data available</p>
      </div>
    );
  }

  return (
    <div className="h-40 w-full" role="img" aria-label="RSI 14-period chart">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 5, right: 20, left: 10, bottom: 5 }}>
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
          <YAxis tick={{ fontSize: 11 }} domain={[0, 100]} />
          <Tooltip
            labelFormatter={(label) => `Date: ${label}`}
            formatter={(value) => [`${Number(value).toFixed(1)}`, 'RSI(14)']}
          />
          <ReferenceLine y={70} stroke="#ef4444" strokeDasharray="3 3" label={{ value: 'Overbought', fontSize: 10, fill: '#ef4444' }} />
          <ReferenceLine y={30} stroke="#22c55e" strokeDasharray="3 3" label={{ value: 'Oversold', fontSize: 10, fill: '#22c55e' }} />
          <Line
            type="monotone"
            dataKey="value"
            stroke="#6366f1"
            strokeWidth={2}
            dot={false}
            name="RSI(14)"
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
