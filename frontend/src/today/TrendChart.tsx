import { useMemo, useState, type PointerEvent } from "react";
import { percent } from "../format";
import type { TrendPoint } from "../types";
import "./trend.css";

const series = ["spy", "qqq"] as const;
type Series = typeof series[number];
const colors = {spy: "var(--accent)", qqq: "var(--qqq)"};

function layout(data: TrendPoint[], solo: Series | null) {
  const keys = solo ? [solo] : series;
  const values = data.flatMap(point => keys.map(key => point[key])).filter((v): v is number => v !== null);
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  const rough = (high - low || 2) / 4;
  const base = 10 ** Math.floor(Math.log10(rough));
  const step = ([1, 2, 2.5, 5, 10].find(n => n * base >= rough) ?? 10) * base;
  const first = high === low ? -2 : Math.floor(low / step);
  const last = high === low ? 2 : Math.ceil(high / step);
  const ticks = Array.from({length: last - first + 1}, (_, i) => Number(((first + i) * step).toPrecision(5)));
  const x = (i: number) => 100 * i / (data.length - 1);
  const y = (value: number) => 100 * (last - value / step) / (last - first);
  const lines = keys.map(key => ({
    key,
    path: data.map((point, i) => {
      const value = point[key];
      if (value === null) return "";
      // Missing prices break the line instead of implying an interpolated quote.
      return (data[i - 1]?.[key] == null ? "M" : "L") + x(i) + " " + y(value);
    }).join(" "),
  }));
  return {x, y, ticks, lines};
}

// The market panel supplies at least two observations, equally spaced by trading session.
export default function TrendChart({data, solo}: {data: TrendPoint[]; solo: Series | null}) {
  const {x, y, ticks, lines} = useMemo(() => layout(data, solo), [data, solo]);
  const [cursor, setCursor] = useState<number | null>(null);
  const end = data.length - 1;
  const index = Math.min(cursor ?? end, end);
  const point = data[index];
  const labels = lines.map(({key}) => key.toUpperCase() + " " + percent(point[key], 2));
  function inspect(event: PointerEvent<HTMLDivElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    setCursor(Math.max(0, Math.min(end, Math.round(end * (event.clientX - rect.left) / rect.width))));
  }
  return <div className="trend-plot" role="slider" tabIndex={0}
    aria-label="近 90 根 K 线相对走势" aria-valuemin={1} aria-valuemax={data.length}
    aria-valuenow={index + 1} aria-valuetext={[point.date, ...labels].join(" ")}
    onPointerMove={inspect} onPointerDown={inspect}
    onPointerLeave={event => { if (event.pointerType === "mouse") setCursor(null); }}
    onFocus={() => setCursor(i => i ?? end)} onBlur={() => setCursor(null)}
    onKeyDown={event => {
      const keys: Record<string, number> = {
        ArrowLeft: index - 1, ArrowRight: index + 1, ArrowDown: index - 1, ArrowUp: index + 1,
        Home: 0, End: end,
      };
      if (event.key === "Escape") setCursor(null);
      if (!Object.hasOwn(keys, event.key)) return;
      event.preventDefault();
      setCursor(Math.max(0, Math.min(end, keys[event.key])));
    }}>
    {ticks.map(tick => <span key={tick} className="trend-tick" style={{top: y(tick) + "%"}}>{tick}%</span>)}
    <div className="trend-dates">
      <span>{data[0].date.slice(5)}</span>
      {end >= 4 && <span>{data[Math.round(end / 2)].date.slice(5)}</span>}
      <span>{data[end].date.slice(5)}</span>
    </div>
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      {ticks.map(tick => <path key={tick} d={"M0 " + y(tick) + " H100"}
        stroke={tick ? "var(--line)" : "var(--edge)"} strokeDasharray={tick ? "3 3" : undefined}/>)}
      {lines.map(({key, path}) => <path key={key} d={path} stroke={colors[key]} strokeWidth="2.2"/>)}
      {cursor !== null && <path d={"M" + x(index) + " 0 V100"} stroke="var(--muted)" strokeDasharray="3 3"/>}
    </svg>
    {cursor !== null && <>
      {lines.map(({key}) => point[key] !== null && <i key={key}
        style={{background: colors[key], left: x(index) + "%", top: y(point[key]) + "%"}}/>)}
      <div className="trend-tip" style={index > end / 2 ? {left: 4} : {right: 4}}>
        {point.date}
        {labels.map(label => <strong key={label}>{label}</strong>)}
      </div>
    </>}
  </div>;
}
