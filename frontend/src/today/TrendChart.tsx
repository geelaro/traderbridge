import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { TrendPoint } from "../types";

export default function TrendChart({ data, solo }: { data: TrendPoint[]; solo: "spy" | "qqq" | null }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ top: 10, right: 8, left: -6, bottom: 0 }}>
        <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false} />
        <ReferenceLine y={0} stroke="#92a8ad" />
        <XAxis dataKey="date" axisLine={false} tickLine={false} minTickGap={34}
          tickFormatter={(value: string) => value.slice(5)} tick={{ fill: "var(--muted)", fontSize: 12, fontWeight: 500 }} />
        <YAxis axisLine={false} tickLine={false} tickFormatter={(value: number) => `${value}%`}
          tick={{ fill: "var(--muted)", fontSize: 12, fontWeight: 500 }} width={48} />
        <Tooltip labelFormatter={(label) => String(label)}
          formatter={(value, name) => [typeof value === "number" ? `${value.toFixed(2)}%` : "—", String(name).toUpperCase()]} />
        <Line hide={solo === "qqq"} dataKey="spy" name="SPY" type="linear" stroke="var(--accent)" strokeWidth={2.2} dot={false} activeDot={{ r: 4 }} />
        <Line hide={solo === "spy"} dataKey="qqq" name="QQQ" type="linear" stroke="var(--qqq)" strokeWidth={2.2} dot={false} activeDot={{ r: 4 }} />
      </LineChart>
    </ResponsiveContainer>
  );
}
