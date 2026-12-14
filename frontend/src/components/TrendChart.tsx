import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { TrendPoint } from "../types";

export default function TrendChart({ data }: { data: TrendPoint[] }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ top: 10, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid stroke="#e9eeeb" strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="date" axisLine={false} tickLine={false} minTickGap={34}
          tickFormatter={(value: string) => value.slice(5)} tick={{ fill: "#84908b", fontSize: 11 }} />
        <YAxis axisLine={false} tickLine={false} tickFormatter={(value: number) => `${value}%`}
          tick={{ fill: "#84908b", fontSize: 11 }} width={48} />
        <Tooltip labelFormatter={(label) => String(label)}
          formatter={(value, name) => [typeof value === "number" ? `${value.toFixed(2)}%` : "—", String(name).toUpperCase()]} />
        <Line dataKey="spy" name="SPY" type="monotone" stroke="#146c67" strokeWidth={2.2} dot={false} activeDot={{ r: 4 }} />
        <Line dataKey="qqq" name="QQQ" type="monotone" stroke="#d49a43" strokeWidth={2.2} dot={false} activeDot={{ r: 4 }} />
      </LineChart>
    </ResponsiveContainer>
  );
}
