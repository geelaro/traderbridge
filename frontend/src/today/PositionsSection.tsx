import { SymbolDrawer } from "../components/SymbolDrawer";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ChevronRight, Search, ShieldAlert } from "lucide-react";
import { isIndicatorOnly, money, percent, shortDate, signedTone } from "../format";
import type { PositionItem, PositionsResponse } from "../types";
import { EmptyState, ErrorBlock, ErrorsNotice, LoadingBlock, SectionHeader, SentimentTag, ToneValue } from "../components/Shared";

export default function PositionsSection({ data, loading, error, onRetry }: {
  data: PositionsResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  const [filter, setFilter] = useState<"open" | "all">("open");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<PositionItem | null>(null);
  const close = useCallback(() => setSelected(null), []);
  useEffect(() => setSelected(null), [data]);
  const visible = useMemo(() => (data?.items ?? [])
    .filter((item) => (filter === "all" || item.status === "持有") && item.symbol.includes(query.trim().toUpperCase()))
    .sort((a, b) => Number(b.near_stop) - Number(a.near_stop) || a.symbol.localeCompare(b.symbol)), [data, filter, query]);

  return (
    <section className="workspace-section positions-section" aria-label="策略持仓">
      <SectionHeader title="策略持仓" subtitle={data ? `${data.near_stop_count} 个临近止损` : "策略回放"}>
        {data && <span className="section-count">{data.open_count}</span>}
      </SectionHeader>
      {loading ? <LoadingBlock rows={4} /> : error || !data ? <ErrorBlock message={error ?? "策略持仓不可用"} onRetry={onRetry} /> : (
        <>
          <div className="list-toolbar">
            <div className="segmented-control" role="group" aria-label="策略持仓状态筛选">
              <button type="button" aria-pressed={filter === "open"} className={filter === "open" ? "active" : ""} onClick={() => setFilter("open")}>持有</button>
              <button type="button" aria-pressed={filter === "all"} className={filter === "all" ? "active" : ""} onClick={() => setFilter("all")}>全部</button>
            </div>
            <label className="search-field"><Search size={16} aria-hidden="true" /><input type="search" value={query}
              onChange={(event) => setQuery(event.target.value)} placeholder="搜索标的" aria-label="搜索策略持仓标的" /></label>
          </div>
          <div className="data-list position-list">
            <div className="data-list-head position-grid" aria-hidden="true"><span>标的 / 状态</span><span>当前价</span><span>浮动收益</span><span>距止损</span><span>个股情绪</span><span>数据日期</span><span /></div>
            {visible.map((item, index) => <button type="button" className="data-row position-grid position-row"
              key={`${item.symbol}-${item.strategy}-${index}`} onClick={() => setSelected(item)} aria-label={`查看 ${item.symbol} 策略持仓详情`}>
              <span className="symbol-cell"><strong>{item.symbol}</strong><small>{isIndicatorOnly(item.symbol) ? "大盘指标" : item.status} · {item.direction === "LONG" ? "多头" : item.direction === "SHORT" ? "空头" : "空仓"}</small></span>
              <span className="price-cell tabular">{money(item.current_price, item.symbol)}</span>
              <span className="pnl-cell tabular"><ToneValue tone={signedTone(item.pnl_pct)}>{percent(item.pnl_pct, 2, true)}</ToneValue></span>
              <span className="distance-cell">{item.near_stop && <ShieldAlert size={14} aria-label="临近止损" />}<span className="tabular">{percent(item.distance_pct, 2)}</span></span>
              <span className="sentiment-cell"><SentimentTag sentiment={item.sentiment} /></span>
              <span className="date-cell tabular">{shortDate(item.price_as_of)}</span>
              <ChevronRight className="row-chevron" size={17} aria-hidden="true" />
            </button>)}
          </div>
          {visible.length === 0 && <div><EmptyState title={filter === "open" && data.open_count === 0 ? "当前无策略持仓" : "没有匹配的持仓"} />
            {filter === "open" && data.items.length > 0 && <button type="button" className="text-command show-all-command" onClick={() => setFilter("all")}>查看全部状态</button>}
          </div>}
          <ErrorsNotice errors={data.errors} />
        </>
      )}
      {selected && <SymbolDrawer symbol={selected.symbol} date={data?.target_date} item={selected} onClose={close} />}
    </section>
  );
}
