import { useState, type ReactNode } from "react";
import { EmptyState } from "./Shared";

type RecordProps<T> = {headers: string[]; empty?: string} & (
  | {rows: ReactNode[][]; renderRow?: undefined}
  | {rows: T[]; renderRow: (row: T) => ReactNode[]}
);

const pageSize = 12;

export function Records<T>(props: RecordProps<T>) {
  const {headers, rows, empty = "暂无记录"} = props;
  const [page, setPage] = useState(0);
  const last = Math.ceil(rows.length / pageSize) - 1;
  const current = Math.min(page, last);
  if (!rows.length) return <div className="signal-empty"><EmptyState title={empty} /></div>;
  const start = current * pageSize;
  const visible = props.renderRow
    ? props.rows.slice(start, start + pageSize).map(props.renderRow)
    : props.rows.slice(start, start + pageSize);
  return <>
    <div className="records"><table>
      <thead><tr>{headers.map(label => <th key={label}>{label}</th>)}</tr></thead>
      <tbody>{visible.map((row, i) =>
        <tr key={start + i}>{row.map((cell, j) =>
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
