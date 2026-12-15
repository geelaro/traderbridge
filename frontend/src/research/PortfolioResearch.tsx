import { lazy, Suspense, useState } from "react";
import type { FormEvent } from "react";
import { BarChart3, Play } from "lucide-react";
import { useApiResource } from "../api";
import { money, number, percent, shortDate, signedTone } from "../format";
import type { ConfigurationResponse, PortfolioBacktestResponse } from "../types";
import BacktestTrades from "./BacktestTrades";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader, ToneValue } from "../components/Shared";

const BacktestChart = lazy(() => import("./BacktestChart"));
type PortfolioParams = { strategy: string; allocation: "equal" | "dynamic_equal"; years: number };
const DEFAULT: PortfolioParams = { strategy: "weekly_macd_kdj", allocation: "dynamic_equal", years: 2 };

function PnlAttribution({ data }: { data: PortfolioBacktestResponse["pnl_attribution"] }) {
  const months = data.by_month.map((row) => row.month);
  const [startMonth, setStartMonth] = useState(months[0] ?? "");
  const [endMonth, setEndMonth] = useState(months[months.length - 1] ?? "");
  const byMonth = data.by_month.filter((row) => row.month >= startMonth && row.month <= endMonth);
  const maxSymbol = Math.max(1, ...data.by_symbol.map((row) => Math.abs(row.pnl)));
  const maxMonth = Math.max(1, ...byMonth.map((row) => Math.abs(row.pnl)));
  const rangeTotal = byMonth.reduce((sum, row) => sum + row.pnl, 0);

  return <section className="workspace-section" aria-label="收益归因">
    <SectionHeader title="收益归因" subtitle="已平仓交易" />
    <div className="portfolio-attribution-grid">
      <div>
        <h3>按标的 <small>全区间</small></h3>
        {data.by_symbol.length ? <div className="attribution-list">{data.by_symbol.map((row) => <div className="attribution-row" key={row.symbol}>
          <strong>{row.symbol}</strong><span className="attribution-track"><span className={row.pnl >= 0 ? "positive" : "negative"} style={{ width: `${Math.max(2, Math.abs(row.pnl) / maxSymbol * 100)}%` }} /></span>
          <span className="tabular"><ToneValue tone={signedTone(row.pnl)}>{money(row.pnl)}</ToneValue></span><small>{row.trades} 笔 · 胜率 {percent(row.win_rate_pct, 0)}</small>
        </div>)}</div> : <EmptyState title="暂无已平仓交易" />}
      </div>
      <div>
        <div className="attribution-heading"><h3>按月</h3>{months.length > 0 && <div className="attribution-range">
          <select aria-label="起始月" value={startMonth} onChange={(event) => { setStartMonth(event.target.value); if (event.target.value > endMonth) setEndMonth(event.target.value); }}>{months.map((month) => <option key={month}>{month}</option>)}</select>
          <span>—</span><select aria-label="结束月" value={endMonth} onChange={(event) => { setEndMonth(event.target.value); if (event.target.value < startMonth) setStartMonth(event.target.value); }}>{months.map((month) => <option key={month}>{month}</option>)}</select>
        </div>}</div>
        {byMonth.length ? <><div className="attribution-total"><span>所选月份已平仓 PnL</span><strong><ToneValue tone={signedTone(rangeTotal)}>{money(rangeTotal)}</ToneValue></strong></div><div className="attribution-list month-list">{byMonth.map((row) => <div className="attribution-row" key={row.month}>
          <strong>{row.month}</strong><span className="attribution-track"><span className={row.pnl >= 0 ? "positive" : "negative"} style={{ width: `${Math.max(2, Math.abs(row.pnl) / maxMonth * 100)}%` }} /></span>
          <span className="tabular"><ToneValue tone={signedTone(row.pnl)}>{money(row.pnl)}</ToneValue></span><small>{row.trades} 笔</small>
        </div>)}</div></> : <EmptyState title="所选月份无已平仓交易" />}
      </div>
    </div>
  </section>;
}

function DrawdownAttribution({ episodes }: { episodes: PortfolioBacktestResponse["drawdown_attribution"] }) {
  const [selected, setSelected] = useState(0);
  const episode = episodes[selected];
  if (!episode) return null;
  return <section className="workspace-section" aria-label="回撤归因">
    <SectionHeader title="回撤归因" subtitle="历史区间">
      <select className="episode-select" aria-label="回撤区间" value={selected} onChange={(event) => setSelected(Number(event.target.value))}>
        {episodes.map((item, index) => <option value={index} key={`${item.peak_date}-${item.trough_date}`}>{shortDate(item.peak_date)} — {shortDate(item.trough_date)}</option>)}
      </select>
    </SectionHeader>
    <div className="drawdown-head"><strong className="tone-text-red">{percent(episode.depth_pct, 1)}</strong><span>{money(episode.depth_usd)} · {episode.n_trades_in_window} 笔重叠交易</span><span>{episode.recovery_date ? `恢复 ${shortDate(episode.recovery_date)}` : "尚未恢复"}</span></div>
    {episode.by_symbol.length ? <div className="drawdown-list">{episode.by_symbol.map((row) => <div key={row.symbol}><strong>{row.symbol}</strong><span>{row.n_trades} 笔</span><span><ToneValue tone={signedTone(row.pnl)}>{money(row.pnl)}</ToneValue></span></div>)}</div> : <EmptyState title="该区间无重叠的已平仓交易" />}
    <p className="attribution-footnote">按区间内重叠交易估算，不等同于逐日持仓市值归因。未解释差额 {money(episode.unexplained_usd)}。</p>
  </section>;
}

function PortfolioResult({ data }: { data: PortfolioBacktestResponse }) {
  const [chartMode, setChartMode] = useState<"equity" | "drawdown">("equity");
  const activeChart = chartMode === "drawdown" && data.underwater.length > 0 ? "drawdown" : "equity";
  const risk = data.portfolio_risk;
  const weights = Object.entries(risk.top_weights_pct);
  const metrics = data.metrics;

  return <>
    <div className="research-result-heading"><div><strong>{data.symbols.length} 个请求标的</strong><span>{data.strategy} · {data.allocation === "equal" ? "固定等权" : "动态等权"}</span></div><span>{shortDate(data.start)} — {shortDate(data.data_as_of)}</span></div>
    {data.symbols.some((symbol) => /^\d{6}$/.test(symbol)) && <p className="research-caution">含 A 股标的，现有组合引擎未做汇率换算；金额、归因和收益率不可作为跨市场业绩依据。</p>}
    <div className="research-metrics">
      <div><span>组合总收益</span><strong><ToneValue tone={signedTone(metrics.total_return_pct)}>{percent(metrics.total_return_pct, 1, true)}</ToneValue></strong></div>
      <div><span>年化收益</span><strong>{percent(metrics.cagr_pct, 1, true)}</strong></div>
      <div><span>夏普比率</span><strong>{number(metrics.sharpe_ratio, 2)}</strong></div>
      <div><span>最大回撤</span><strong className="tone-text-red">{percent(metrics.max_drawdown_pct, 1)}</strong></div>
      <div><span>胜率</span><strong>{percent(metrics.win_rate_pct, 1)}</strong></div>
      <div><span>交易 / 拦截</span><strong>{metrics.total_trades} / {data.rejection_count}</strong></div>
    </div>
    <div className="research-chart-heading"><div><BarChart3 size={16} aria-hidden="true" /><h3>{activeChart === "equity" ? "组合权益" : "水下曲线"}</h3></div><div className="segmented-control" role="group" aria-label="组合图表">
      <button type="button" className={activeChart === "equity" ? "active" : ""} aria-pressed={activeChart === "equity"} onClick={() => setChartMode("equity")}>权益</button>
      <button type="button" disabled={data.underwater.length === 0} className={activeChart === "drawdown" ? "active" : ""} aria-pressed={activeChart === "drawdown"} onClick={() => setChartMode("drawdown")}>回撤</button>
    </div></div>
    <div className="research-chart" role="img" aria-label={activeChart === "equity" ? "组合权益曲线" : "组合水下回撤曲线"}><Suspense fallback={<div className="chart-loading" />}><BacktestChart equity={data.equity} underwater={data.underwater} mode={activeChart} /></Suspense></div>
    <div className="research-risk-strip">
      <div><span>当前回撤</span><strong>{percent(risk.current_drawdown_pct, 1)}</strong></div>
      <div><span>最长回撤</span><strong>{risk.longest_drawdown_bars} 根 K 线</strong></div>
      <div><span>期末敞口</span><strong>{percent(risk.last_exposure_pct, 1)}</strong></div>
      <div><span>平均敞口</span><strong>{percent(risk.avg_exposure_pct, 1)}</strong></div>
      <div><span>持仓时间</span><strong>{percent(risk.invested_time_pct, 1)}</strong></div>
      <div><span>Sortino</span><strong>{number(data.risk_adjusted?.sortino, 2)}</strong></div>
    </div>
    <details className="research-disclosure"><summary>请求标的 ({data.symbols.length})</summary><div className="portfolio-symbols">{data.symbols.map((symbol) => <span key={symbol}>{symbol}</span>)}</div></details>
    {weights.length > 0 && <details className="research-disclosure"><summary>期末主要权重</summary><div className="research-indicators">{weights.map(([symbol, weight]) => <div key={symbol}><span>{symbol}</span><strong>{percent(weight, 1)}</strong></div>)}</div></details>}
    {data.rejection_count > 0 && <details className="research-disclosure"><summary>拦截原因 ({data.rejection_count})</summary><div className="research-indicators">{Object.entries(data.rejection_reasons).map(([reason, count]) => <div key={reason}><span>{reason}</span><strong>{count}</strong></div>)}</div></details>}
    <PnlAttribution key={`pnl-${data.strategy}-${data.allocation}-${data.start}-${data.data_as_of}`} data={data.pnl_attribution} />
    <DrawdownAttribution key={`drawdown-${data.strategy}-${data.allocation}-${data.start}-${data.data_as_of}`} episodes={data.drawdown_attribution} />
    <BacktestTrades key={`trades-${data.strategy}-${data.allocation}-${data.start}-${data.data_as_of}`} trades={data.trades} />
  </>;
}

export default function PortfolioResearch({ targetDate, refreshKey, onRetry }: { targetDate: string; refreshKey: number; onRetry: () => void }) {
  const [draft, setDraft] = useState<PortfolioParams>(DEFAULT);
  const [submitted, setSubmitted] = useState<PortfolioParams>(DEFAULT);
  const config = useApiResource<ConfigurationResponse>("/api/v1/config", refreshKey);
  const params = new URLSearchParams({ strategy: submitted.strategy, allocation: submitted.allocation, years: String(submitted.years), date: targetDate });
  const backtest = useApiResource<PortfolioBacktestResponse>(`/api/v1/backtest/portfolio?${params}`, refreshKey);
  const strategies = config.data?.strategy_names ?? [draft.strategy];

  function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitted(draft);
  }

  return <section className="workspace-section research-primary" aria-label="组合回测">
    <SectionHeader title="组合回测" subtitle={config.data ? `${config.data.watchlist.length} 个 Watchlist 标的` : undefined} />
    <form className="research-form portfolio-form" onSubmit={run}>
      <label><span>策略</span><select aria-label="组合策略" value={draft.strategy} onChange={(event) => setDraft({ ...draft, strategy: event.target.value })}>{strategies.map((name) => <option value={name} key={name}>{name}</option>)}</select></label>
      <div className="research-form-field"><span>分配方式</span><span className="segmented-control portfolio-allocation" role="group" aria-label="组合分配方式"><button type="button" className={draft.allocation === "dynamic_equal" ? "active" : ""} aria-pressed={draft.allocation === "dynamic_equal"} onClick={() => setDraft({ ...draft, allocation: "dynamic_equal" })}>动态等权</button><button type="button" className={draft.allocation === "equal" ? "active" : ""} aria-pressed={draft.allocation === "equal"} onClick={() => setDraft({ ...draft, allocation: "equal" })}>固定等权</button></span></div>
      <label><span>区间</span><select aria-label="组合区间" value={draft.years} onChange={(event) => setDraft({ ...draft, years: Number(event.target.value) })}>{[1, 2, 3, 4, 5, 7, 10].map((years) => <option value={years} key={years}>{years} 年</option>)}</select></label>
      <button type="submit" className="primary-button"><Play size={15} fill="currentColor" aria-hidden="true" />运行回测</button>
    </form>
    {config.error && <p className="research-form-error" role="alert">策略列表不可用：{config.error}</p>}
    {backtest.loading ? <LoadingBlock rows={5} /> : backtest.error || !backtest.data ? <ErrorBlock message={backtest.error ?? "组合回测不可用"} onRetry={onRetry} /> : <PortfolioResult key={`${backtest.data.strategy}-${backtest.data.allocation}-${backtest.data.start}-${backtest.data.data_as_of}`} data={backtest.data} />}
  </section>;
}
