import { useCallback, useEffect, useMemo, useState } from "react";
import { ChevronRight, Crosshair, Search, TriangleAlert } from "lucide-react";
import { actionReasonText, actionTone, isIndicatorOnly, money, number, percent, riskTone, shortDate } from "../format";
import type { ProximityItem, SignalItem, SignalsResponse } from "../types";
import { Drawer, EmptyState, ErrorBlock, ErrorsNotice, LoadingBlock, RiskBadge, SectionHeader, SentimentTag } from "./Shared";

type SignalFilter = "all" | "open" | "close";

function SignalDetail({ item, onClose }: { item: SignalItem; onClose: () => void }) {
  const indicators = Object.entries(item.indicators).filter(([key]) => !key.startsWith("_"));
  const isEntry = item.action.startsWith("open_");
  return (
    <Drawer title={item.symbol} subtitle={`${item.name} · ${item.strategy}`} onClose={onClose}>
      <div className="drawer-lead">
        <span className={`action-badge tone-${actionTone(item.action)}`}>{item.action_label}</span>
        <span>数据截至 {shortDate(item.bar_date)}</span>
        {isIndicatorOnly(item.symbol) && <span className="indicator-tag">大盘指标</span>}
        {item.primary && <span className="primary-tag">主策略</span>}
      </div>
      {item.action_reason && <p className="drawer-reason" title={item.action_reason}>{actionReasonText(item.action_reason, item.action)}</p>}
      <div className="detail-metrics">
        <div><span>触发价</span><strong>{money(item.price, item.symbol)}</strong></div>
        <div><span>ATR</span><strong>{item.atr > 0 ? money(item.atr, item.symbol) : "—"}</strong></div>
        <div><span>{isEntry ? "参考止损" : "策略动作"}</span><strong>{isEntry ? money(item.stop_price, item.symbol) : item.action_label}</strong>{isEntry && <small>{percent(item.stop_pct, 2, true)}</small>}</div>
        <div><span>{isEntry ? "参考止盈" : "触发日期"}</span><strong>{isEntry ? money(item.target_price, item.symbol) : shortDate(item.bar_date)}</strong>{isEntry && <small>{percent(item.target_pct, 2, true)}</small>}</div>
      </div>
      <div className="detail-section">
        <h3>个股情绪</h3>
        <div className="detail-inline"><SentimentTag sentiment={item.sentiment} /><span>RSI14 {number(item.sentiment?.rsi14)}</span><span>距 MA200 {percent(item.sentiment?.vs_ma200_pct, 1, true)}</span></div>
        <p className="detail-date">截至 {shortDate(item.sentiment?.as_of)}</p>
      </div>
      <div className="detail-section">
        <h3>方向风险</h3>
        {(["long", "short"] as const).map((side) => {
          const risk = item.directional_risk[side];
          return (
            <div className={`direction-risk tone-border-${riskTone(risk?.level)}`} key={side}>
              <div><strong>{side === "long" ? "多头" : "空头"}</strong><RiskBadge level={risk?.level} /></div>
              <p>{risk?.reasons?.length ? risk.reasons.join("；") : "数据不足"}</p>
            </div>
          );
        })}
      </div>
      <div className="detail-section">
        <h3>触发指标</h3>
        {indicators.length ? <div className="indicator-list">{indicators.map(([key, value]) => <div key={key}><span>{key}</span><strong>{number(value, 3)}</strong></div>)}</div> : <p className="text-muted">无指标快照</p>}
      </div>
      {item.other_strategies.length > 0 && <div className="detail-section">
        <h3>其它策略观察</h3>
        <div className="other-strategies">{item.other_strategies.map((other, index) => (
          <div key={`${other.strategy}-${index}`}><span>{other.strategy}</span><strong>{other.action_label}</strong><small>{shortDate(other.bar_date)}</small></div>
        ))}</div>
      </div>}
    </Drawer>
  );
}

export function SignalsSection({ data, loading, error, onRetry }: {
  data: SignalsResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  const [filter, setFilter] = useState<SignalFilter>("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<SignalItem | null>(null);
  const close = useCallback(() => setSelected(null), []);
  useEffect(() => setSelected(null), [data]);
  const visible = useMemo(() => (data?.items ?? []).filter((item) => {
    const matchesMode = filter === "all" || item.action.startsWith(`${filter}_`);
    const term = query.trim().toUpperCase();
    return matchesMode && (!term || item.symbol.includes(term) || item.name.toUpperCase().includes(term));
  }), [data, filter, query]);

  return (
    <section className={data?.items.length === 0 ? "workspace-section quiet-signals" : "workspace-section"} aria-label="今日信号">
      <SectionHeader title="今日信号" subtitle={data ? `${data.observed_symbols} / ${data.requested_symbols} 个标的已扫描` : undefined}>
        {data && (data.items.length ? <span className="section-count">{data.items.length}</span> :
          <span className="signal-status">{data.observed_symbols === 0 ? "暂无扫描结果" :
            data.missing_symbols.length ? "已扫描标的无策略动作" : "该日期无策略动作"}</span>)}
      </SectionHeader>
      {loading ? <LoadingBlock rows={4} /> : error || !data ? <ErrorBlock message={error ?? "信号不可用"} onRetry={onRetry} /> : (
        <>
          {data.items.length > 0 && <div className="list-toolbar">
            <div className="segmented-control" role="group" aria-label="信号方向筛选">
              {([["all", "全部"], ["open", "开仓"], ["close", "平仓"]] as const).map(([value, label]) => (
                <button key={value} type="button" aria-pressed={filter === value}
                  className={filter === value ? "active" : ""} onClick={() => setFilter(value)}>{label}</button>
              ))}
            </div>
            <label className="search-field"><Search size={16} aria-hidden="true" /><input type="search" value={query}
              onChange={(event) => setQuery(event.target.value)} placeholder="搜索标的" aria-label="搜索信号标的" /></label>
          </div>}
          {data.missing_symbols.length > 0 && <div className="data-note">{data.missing_symbols.length} 个标的缺少扫描结果：{data.missing_symbols.join("、")}</div>}
          {visible.length > 0 && <div className="data-list signal-list">
            <div className="data-list-head signal-grid" aria-hidden="true"><span>标的</span><span>动作</span><span>个股情绪</span><span>触发价</span><span>策略</span><span>K 线日期</span><span /></div>
            {visible.map((item, index) => (
              <button type="button" className="data-row signal-grid signal-row" key={`${item.symbol}-${item.strategy}-${item.action}-${index}`}
                onClick={() => setSelected(item)} aria-label={`查看 ${item.symbol} ${item.action_label} 信号详情`}>
                <span className="symbol-cell"><strong>{item.symbol}</strong><small>{isIndicatorOnly(item.symbol) ? "大盘指标" : item.name}</small></span>
                <span className="action-cell"><span className={`action-badge tone-${actionTone(item.action)}`}>{item.action_label}</span></span>
                <span className="sentiment-cell"><SentimentTag sentiment={item.sentiment} /></span>
                <span className="price-cell tabular">{money(item.price, item.symbol)}</span>
                <span className="strategy-cell">{item.strategy}{item.primary && <small>主策略</small>}</span>
                <span className="date-cell tabular">{shortDate(item.bar_date)}</span>
                <ChevronRight className="row-chevron" size={17} aria-hidden="true" />
              </button>
            ))}
          </div>}
          {visible.length === 0 && data.items.length > 0 && <div className="signal-empty"><EmptyState title="没有匹配的信号"/></div>}
          <ErrorsNotice errors={data.errors} />
        </>
      )}
      {selected && <SignalDetail item={selected} onClose={close} />}
    </section>
  );
}

function ProximityRow({ item }: { item: ProximityItem }) {
  return (
    <details className="proximity-row">
      <summary>
        <span className={`proximity-level proximity-${item.max_level}`}>
          {item.max_level === "alert" ? <TriangleAlert size={15} aria-hidden="true" /> : <Crosshair size={15} aria-hidden="true" />}
          {item.max_level === "alert" ? "临界" : item.max_level === "warn" ? "接近" : "关注"}
        </span>
        <strong>{item.symbol}</strong>
        <span>{item.n_strategies} 个策略 · {item.n_warnings} 项提示</span>
        <ChevronRight size={16} className="proximity-chevron" aria-hidden="true" />
      </summary>
      <div className="proximity-details">
        {Object.entries(item.by_strategy).map(([strategy, warnings]) => <div key={strategy}>
          <h3>{strategy}</h3>
          <ul>{warnings.map((warning, index) => <li key={`${warning.type}-${index}`} className={`warning-${warning.level}`}>{warning.message}</li>)}</ul>
        </div>)}
      </div>
    </details>
  );
}

export function ProximitySection({ data, loading, error, onRetry }: {
  data: SignalsResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  return (
    <section className="workspace-section" aria-label="接近触发">
      <SectionHeader title="接近触发" subtitle="观察指标"><span className="section-count">{data?.proximity.length ?? "—"}</span></SectionHeader>
      {loading ? <LoadingBlock rows={2} /> : error || !data ? <ErrorBlock message={error ?? "接近触发数据不可用"} onRetry={onRetry} /> :
        data.proximity.length ? <div className="proximity-list">{data.proximity.map((item) => <ProximityRow item={item} key={item.symbol} />)}</div> :
          <EmptyState title="暂无接近触发的指标" />}
    </section>
  );
}
