import Operations from "./Operations";
import Decisions from "./Decisions";
import { useState } from "react";
import { useApiResource } from "../api";
import { localToday, money, percent, shortDate, signedTone } from "../format";
import { ErrorBlock, LoadingBlock, SectionHeader, ToneValue } from "./Shared";
import { Metrics, Records } from "./Records";

export type PageProps = { targetDate: string; refreshKey: number; onRetry: () => void };
export type Trade = { symbol: string; exit_date: string; side: string; qty: number; entry_price: number; exit_price: number; pnl: number; pnl_pct: number; order_id: string | null };
type Pnl = {
  since: string | null; until: string;
  realized: { total: number; n_trades: number; n_wins: number; n_losses: number; win_rate_pct: number;
    avg_win: number; avg_loss: number; by_symbol: Record<string, number>; by_month: Record<string, number>; trades: Trade[] };
  unrealized: { n_positions: number; by_symbol: Array<{ symbol: string; entry_date: string | null; direction: string;
    strategy: string | null; entry_price: number; current_price: number; pnl: number; pnl_pct: number }> };
};

function gain(value: number, symbol: string) {
  return <ToneValue tone={signedTone(value)}>{money(value, symbol)}</ToneValue>;
}

export function Trades({ trades }: { trades: Trade[] }) {
  const [symbol, setSymbol] = useState("");
  const filtered = trades.filter(t => !symbol || t.symbol === symbol);
  return <section className="workspace-section">
    <SectionHeader title="平仓明细" subtitle={filtered.length + " 笔"}>
      <select className="episode-select" aria-label="成交标的" value={symbol} onChange={e => setSymbol(e.target.value)}>
        <option value="">全部标的</option>{[...new Set(trades.map(t => t.symbol))].sort().map(s => <option key={s}>{s}</option>)}
      </select>
    </SectionHeader>
    <Records key={symbol} headers={["平仓日期","标的","方向","数量","入场价","出场价","已实现","收益率","订单号"]}
      rows={filtered.map(t => [shortDate(t.exit_date), t.symbol, t.side, t.qty, money(t.entry_price,t.symbol),
        money(t.exit_price,t.symbol), gain(t.pnl,t.symbol), percent(t.pnl_pct,2,true), t.order_id])} />
  </section>;
}

function Results({ data }: { data: Pnl }) {
  const { realized: r, unrealized: u } = data;
  const symbols = Object.keys(r.by_symbol);
  const mixed = new Set(symbols.map(s => /^\d{6}$/.test(s))).size > 1;
  const amount = (v: number) => mixed ? "未折算" : gain(v, symbols[0] ?? "");
  return <>
    {r.n_trades > 0 ? <>
      <Metrics items={{已实现盈亏: amount(r.total), 平仓笔数: r.n_trades, "盈利 / 亏损": r.n_wins + " / " + r.n_losses,
        胜率: percent(r.win_rate_pct), 平均盈利: r.n_wins ? amount(r.avg_win) : "—", 平均亏损: r.n_losses ? amount(r.avg_loss) : "—"}} />
      <div className="portfolio-attribution-grid">
        <Records headers={["标的","已实现盈亏"]} rows={symbols.map(s => [s, gain(r.by_symbol[s],s)])} />
        {!mixed && <Records headers={["月份","已实现盈亏"]} rows={Object.entries(r.by_month).reverse().map(([m,v]) => [m,amount(v)])} />}
      </div>
      <Trades trades={r.trades} />
    </> : <div className="signal-empty"><div className="empty-state">该区间暂无平仓成交</div></div>}
    <section className="workspace-section">
      <SectionHeader title="假设持仓" subtitle={u.n_positions + " 个标的 · 各按 1 股估算，非账户持仓"} />
      <Records headers={["标的","方向","入场日期","入场价","现价","每股浮盈亏","收益率","策略"]}
        rows={u.by_symbol.map(p => [p.symbol, p.direction === "SHORT" ? "做空" : "做多", shortDate(p.entry_date),
          money(p.entry_price,p.symbol), money(p.current_price,p.symbol), gain(p.pnl,p.symbol), percent(p.pnl_pct,2,true), p.strategy])} />
    </section>
  </>;
}

function Profit({ targetDate, refreshKey, onRetry }: PageProps) {
  const [period, setPeriod] = useState("all");
  const { data, loading, error } = useApiResource<Pnl>("/api/v1/pnl?date=" + targetDate + "&period=" + period, refreshKey);
  return <>
    <SectionHeader title="已实现盈亏" subtitle={data && data.since ? shortDate(data.since) + " 至 " + shortDate(data.until) : undefined}>
      <select className="episode-select" value={period} aria-label="盈亏区间" onChange={e => setPeriod(e.target.value)}>
        {Object.entries({"7d":"近 7 天","30d":"近 30 天","90d":"近 90 天",ytd:"今年以来","1y":"近一年",all:"全部"}).map(([k,v]) => <option key={k} value={k}>{v}</option>)}
      </select>
    </SectionHeader>
    {loading ? <LoadingBlock /> : data ? <Results data={data} /> : <ErrorBlock message={error ?? "盈亏不可用"} onRetry={onRetry} />}
  </>;
}

const tabs = { "/performance": "盈亏分析", "/performance/decisions": "决策复盘", "/performance/operations": "运行记录" };

export default function PerformancePage(props: PageProps) {
  const path = window.location.pathname.replace(/\/$/, "");
  const query = props.targetDate === localToday() ? "" : "?date=" + props.targetDate;
  return <main className="main-content">
    <div className="page-title-row"><h1>绩效</h1><span className="page-date">{path.endsWith("/decisions") ? "截至当前" : shortDate(props.targetDate)}</span></div>
    <nav className="research-nav" aria-label="绩效分类">{Object.entries(tabs).map(([href,label]) =>
      <a key={href} href={href + query} aria-current={path === href ? "page" : undefined}>{label}</a>)}</nav>
    {path.endsWith("/decisions") ? <Decisions {...props} /> : path.endsWith("/operations") ?
      <Operations {...props} renderTrades={trades => <Trades trades={trades} />} /> : <Profit {...props} />}
  </main>;
}
