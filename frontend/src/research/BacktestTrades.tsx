import { useMemo, useState } from "react";
import { money, percent, shortDate, signedTone } from "../format";
import type { BacktestTrade } from "../types";
import { EmptyState, SectionHeader, ToneValue } from "../components/Shared";

export default function BacktestTrades({ trades, symbol }: { trades: BacktestTrade[]; symbol?: string }) {
  const [direction, setDirection] = useState<"all" | "LONG" | "SHORT">("all");
  const [filterSymbol, setFilterSymbol] = useState("all");
  const [page, setPage] = useState(0);
  const symbols = useMemo(() => [...new Set(trades.map((item) => item.symbol).filter((value): value is string => !!value))].sort(), [trades]);
  const visible = useMemo(() => trades.filter((trade) =>
    (direction === "all" || trade.direction === direction) && (filterSymbol === "all" || trade.symbol === filterSymbol))
    .sort((a, b) => b.entry_date.localeCompare(a.entry_date)), [trades, direction, filterSymbol]);
  const pageCount = Math.max(1, Math.ceil(visible.length / 10));
  const currentPage = Math.min(page, pageCount - 1);
  const rows = visible.slice(currentPage * 10, (currentPage + 1) * 10);

  return <section className="workspace-section" aria-label="交易明细">
    <SectionHeader title="交易明细" subtitle={`${visible.length} 笔`}>
      <div className="trade-toolbar">
        {!symbol && <select value={filterSymbol} aria-label="交易标的筛选" onChange={(event) => { setFilterSymbol(event.target.value); setPage(0); }}>
          <option value="all">全部标的</option>{symbols.map((item) => <option value={item} key={item}>{item}</option>)}
        </select>}
        <div className="segmented-control" role="group" aria-label="交易方向筛选">
          {([ ["all", "全部"], ["LONG", "多头"], ["SHORT", "空头"] ] as const).map(([value, label]) =>
            <button key={value} type="button" className={direction === value ? "active" : ""} aria-pressed={direction === value}
              onClick={() => { setDirection(value); setPage(0); }}>{label}</button>)}
        </div>
      </div>
    </SectionHeader>
    {rows.length ? <div className="research-trade-list">
      <div className="research-trade-head research-trade-grid" aria-hidden="true"><span>{symbol ? "方向 / 入场" : "标的 / 方向"}</span><span>出场</span><span>入场价</span><span>出场价</span><span>收益</span><span>持仓天</span><span>原因</span></div>
      {rows.map((trade, index) => <div className="research-trade-row research-trade-grid" key={`${trade.symbol}-${trade.entry_date}-${trade.exit_date}-${index}`}>
        <span className="trade-entry"><strong>{trade.symbol ? `${trade.symbol} · ` : ""}{trade.direction === "SHORT" ? "做空" : "做多"}</strong><small>{shortDate(trade.entry_date)}</small></span>
        <span className="trade-exit">{trade.exit_date ? shortDate(trade.exit_date) : "未平仓"}</span>
        <span>{money(trade.entry_price, trade.symbol ?? symbol)}</span>
        <span>{money(trade.exit_price, trade.symbol ?? symbol)}</span>
        <span className="trade-return"><ToneValue tone={signedTone(trade.pnl_pct)}>{percent(trade.pnl_pct, 2, true)}</ToneValue>{!symbol && <small>{money(trade.pnl)}</small>}</span>
        <span>{trade.holding_days ?? "—"}</span>
        <span className="trade-reason" title={trade.exit_reason}>{trade.exit_reason === "end of period" ? "区间结束" : trade.exit_reason.replaceAll("_", " ")}</span>
      </div>)}
    </div> : <div className="signal-empty"><EmptyState title="暂无交易记录" /></div>}
    {pageCount > 1 && <div className="table-pagination"><button type="button" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>上一页</button><span>{currentPage + 1} / {pageCount}</span><button type="button" disabled={currentPage + 1 >= pageCount} onClick={() => setPage(currentPage + 1)}>下一页</button></div>}
  </section>;
}
