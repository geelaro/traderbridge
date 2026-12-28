import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { CurvePoint } from "../types";

export default function BacktestChart({ equity, buyHold = [], underwater, mode }: {
  equity: CurvePoint[];
  buyHold?: CurvePoint[];
  underwater: CurvePoint[];
  mode: "equity" | "drawdown";
}) {
  if (mode === "drawdown") {
    return <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={underwater} margin={{ top: 9, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="date" axisLine={false} tickLine={false} minTickGap={48} tickFormatter={(value: string) => value.slice(0, 7)} tick={{ fill: "var(--muted)", fontSize: 12, fontWeight: 500 }} />
        <YAxis axisLine={false} tickLine={false} width={46} tickFormatter={(value: number) => `${value}%`} tick={{ fill: "var(--muted)", fontSize: 12, fontWeight: 500 }} />
        <Tooltip labelFormatter={(label) => String(label)} formatter={(value) => [typeof value === "number" ? `${value.toFixed(2)}%` : "—", "距前高"]} />
        <Area dataKey="value" type="monotone" stroke="var(--red)" fill="var(--red-bg)" strokeWidth={1.6} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>;
  }

  // The daily benchmark adds gaps between weekly equity observations.
  // Connect observed points without synthesizing values for the tooltip.
  const points = new Map<string, { date: string; strategy: number | null; buyHold: number | null }>();
  equity.forEach((point) => points.set(point.date, { date: point.date, strategy: point.value, buyHold: null }));
  buyHold.forEach((point) => {
    const current = points.get(point.date);
    if (current) current.buyHold = point.value;
    else points.set(point.date, { date: point.date, strategy: null, buyHold: point.value });
  });
  const chartData = [...points.values()].sort((a, b) => a.date.localeCompare(b.date));

  return <ResponsiveContainer width="100%" height="100%">
    <LineChart data={chartData} margin={{ top: 9, right: 12, left: 0, bottom: 0 }}>
      <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false} />
      <XAxis dataKey="date" axisLine={false} tickLine={false} minTickGap={48} tickFormatter={(value: string) => value.slice(0, 7)} tick={{ fill: "var(--muted)", fontSize: 12, fontWeight: 500 }} />
      <YAxis axisLine={false} tickLine={false} width={58} tickFormatter={(value: number) => `$${Math.round(value / 1000)}k`} tick={{ fill: "var(--muted)", fontSize: 12, fontWeight: 500 }} />
      <Tooltip labelFormatter={(label) => String(label)} formatter={(value, name) => [typeof value === "number" ? `$${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}` : "—", name === "strategy" ? "策略" : "买入持有"]} />
      <Line dataKey="strategy" type="linear" stroke="var(--accent)" strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
      {buyHold.length > 0 && <Line dataKey="buyHold" type="linear" stroke="#d49a43" strokeWidth={1.7} dot={false} connectNulls isAnimationActive={false} />}
    </LineChart>
  </ResponsiveContainer>;
}
