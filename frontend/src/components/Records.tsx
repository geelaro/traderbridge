import { useState, type ReactNode } from "react";
import { EmptyState } from "./Shared";

export function Records({ headers, rows, empty = "暂无记录" }: {
  headers: string[]; rows: ReactNode[][]; empty?: string;
}) {
  const [page, setPage] = useState(0);
  const last = Math.ceil(rows.length / 12) - 1;
  const current = Math.min(page, last);
  if (!rows.length) return <div className="signal-empty"><EmptyState title={empty} /></div>;
  return <>
    <div className="records"><table>
      <thead><tr>{headers.map(label => <th key={label}>{label}</th>)}</tr></thead>
      <tbody>{rows.slice(current * 12, current * 12 + 12).map((row, i) =>
        <tr key={current * 12 + i}>{row.map((cell, j) =>
          <td key={headers[j]} data-label={headers[j]}>{cell ?? "—"}</td>)}</tr>)}</tbody>
    </table></div>
    {last > 0 && <div className="table-pagination">
      <button disabled={!current} onClick={() => setPage(current - 1)}>上一页</button>
      {current + 1} / {last + 1}
      <button disabled={current === last} onClick={() => setPage(current + 1)}>下一页</button>
    </div>}
  </>;
}

export function Metrics({ items }: { items: Record<string, ReactNode> }) {
  return <div className="metric-line">{Object.entries(items).map(([name, value]) =>
    <div key={name}><span>{name}</span><strong>{value}</strong></div>)}</div>;
}
