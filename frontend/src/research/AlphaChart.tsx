import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { percent } from "../format";

export default function AlphaChart({points}:{points:Array<{date:string;alpha_annual:number|null}>}) {
  return <ResponsiveContainer width="100%" height="100%">
    <LineChart data={points} margin={{top:8,right:16,left:0,bottom:0}}>
      <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false}/>
      <XAxis dataKey="date" minTickGap={28} tick={{ fill: "var(--muted)", fontSize: 12, fontWeight: 500 }} tickFormatter={v=>String(v).slice(0,10)}/>
      <YAxis tick={{ fill: "var(--muted)", fontSize: 12, fontWeight: 500 }} tickFormatter={v=>percent(v*100,1)}/>
      <ReferenceLine y={0} stroke="#a5b3ab"/>
      <Tooltip formatter={v=>typeof v==="number"?percent(v*100,2,true):"—"}/>
      <Line dataKey="alpha_annual" name="年化 Alpha" stroke="var(--accent)" strokeWidth={2} dot={false} isAnimationActive={false}/>
    </LineChart>
  </ResponsiveContainer>;
}
