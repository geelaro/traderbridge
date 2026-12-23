import { lazy, Suspense, useState } from "react";
import type { FormEvent } from "react";
import { BarChart3, Play, Search } from "lucide-react";
import { useApiResource } from "../api";
import { number, percent, shortDate, signedTone } from "../format";
import ViewNav from "../components/ViewNav";
import type { ConfigurationResponse, SingleBacktestResponse, StrategyComparisonResponse } from "../types";
import { EmptyState, ErrorBlock, ErrorsNotice, LoadingBlock, SectionHeader, ToneValue } from "../components/Shared";
import BacktestTrades from "./BacktestTrades";

const ReviewPage = lazy(() => import("./OpportunityReviews").then(m => ({ default: m.ReviewPage })));
const KnowledgePage = lazy(() => import("./OpportunityReviews").then(m => ({ default: m.KnowledgePage })));
const DecisionCards = lazy(() => import("./DecisionCards"));
const ResearchCatalog = lazy(() => import("./ResearchCatalog"));
const Briefings = lazy(() => import("./Briefings"));
const Opportunities = lazy(() => import("./Opportunities"));
const Brinson = lazy(() => import("./Brinson"));
const Factors = lazy(() => import("./Factors"));
const MonteCarlo = lazy(() => import("./MonteCarlo"));
const Analog = lazy(() => import("./Analog"));
const ForwardReturns = lazy(() => import("./ForwardReturns"));
const SignalHistory = lazy(() => import("./SignalHistory"));
const PortfolioResearch = lazy(() => import("./PortfolioResearch"));
const Execution = lazy(() => import("./Execution"));
const Coverage = lazy(() => import("./Coverage"));
const Company = lazy(() => import("./Company"));
const Evidence = lazy(() => import("./Evidence"));
const BacktestChart = lazy(() => import("./BacktestChart"));
const DEFAULT = { symbol: "AAPL", strategy: "weekly_macd_kdj", years: 4 };

function BacktestResult({ data }: { data: SingleBacktestResponse }) {
  const [chartMode, setChartMode] = useState<"equity" | "drawdown">("equity");
  const activeChart = chartMode === "drawdown" && data.underwater.length > 0 ? "drawdown" : "equity";
  const metrics = data.metrics;
  const excess = metrics.buy_hold_return_pct == null ? null : metrics.total_return_pct - metrics.buy_hold_return_pct;

  return <>
    <div className="research-result-heading">
      <div><strong>{data.symbol}</strong><span>{data.strategy}</span></div>
      <span>{shortDate(data.start)} — {shortDate(data.data_as_of)} · {data.bars} 根 K 线</span>
    </div>
    <div className="research-metrics">
      <div><span>策略总收益</span><strong><ToneValue tone={signedTone(metrics.total_return_pct)}>{percent(metrics.total_return_pct, 1, true)}</ToneValue></strong></div>
      <div><span>买入持有</span><strong><ToneValue tone={signedTone(metrics.buy_hold_return_pct)}>{percent(metrics.buy_hold_return_pct, 1, true)}</ToneValue></strong></div>
      <div><span>超额收益</span><strong><ToneValue tone={signedTone(excess)}>{percent(excess, 1, true)}</ToneValue></strong></div>
      <div><span>年化收益</span><strong>{percent(metrics.cagr_pct, 1, true)}</strong></div>
      <div><span>夏普比率</span><strong>{number(metrics.sharpe_ratio, 2)}</strong></div>
      <div><span>最大回撤</span><strong className="tone-text-red">{percent(metrics.max_drawdown_pct, 1)}</strong></div>
    </div>
    <div className="research-chart-heading">
      <div><BarChart3 size={16} aria-hidden="true" /><h3>{activeChart === "equity" ? "权益曲线" : "水下曲线"}</h3></div>
      <div className="segmented-control" role="group" aria-label="回测图表">
        <button type="button" className={activeChart === "equity" ? "active" : ""} aria-pressed={activeChart === "equity"} onClick={() => setChartMode("equity")}>权益</button>
        <button type="button" disabled={data.underwater.length === 0} className={activeChart === "drawdown" ? "active" : ""} aria-pressed={activeChart === "drawdown"} onClick={() => setChartMode("drawdown")}>回撤</button>
      </div>
    </div>
    <div className="research-chart" role="img" aria-label={activeChart === "equity" ? "策略与买入持有权益曲线" : "策略水下回撤曲线"}>
      <Suspense fallback={<div className="chart-loading" />}><BacktestChart equity={data.equity} buyHold={data.buy_hold} underwater={data.underwater} mode={activeChart} /></Suspense>
    </div>
    {activeChart === "equity" && <div className="research-chart-legend"><span className="legend-strategy" />策略<span className="legend-buyhold" />买入持有</div>}
    <div className="research-risk-strip">
      <div><span>交易</span><strong>{metrics.total_trades}</strong></div>
      <div><span>胜率</span><strong>{percent(metrics.win_rate_pct, 1)}</strong></div>
      <div><span>Sortino</span><strong>{number(data.risk_adjusted?.sortino, 2)}</strong></div>
      <div><span>Calmar</span><strong>{number(data.risk_adjusted?.calmar, 2)}</strong></div>
      <div><span>水下时间</span><strong>{percent(data.drawdown?.pct_time_underwater, 1)}</strong></div>
      <div><span>回本中位数</span><strong>{data.drawdown?.recovery_stats.median_days == null ? "—" : `${number(data.drawdown.recovery_stats.median_days, 0)} 天`}</strong></div>
    </div>
    {data.drawdown?.recovery_stats.still_in_drawdown && <p className="research-caution">当前仍处于回撤，已 {data.drawdown.recovery_stats.current_dd_days ?? "—"} 天未回到前高。</p>}
    <details className="research-disclosure"><summary>更多风险指标</summary><div className="research-indicators">
      <div><span>Omega</span><strong>{number(data.risk_adjusted?.omega, 2)}</strong></div>
      <div><span>Pain Index</span><strong>{percent(data.risk_adjusted?.pain_index_pct, 2)}</strong></div>
      <div><span>Pain Ratio</span><strong>{number(data.risk_adjusted?.pain_ratio, 2)}</strong></div>
      <div><span>盈亏比</span><strong>{number(metrics.profit_factor, 2)}</strong></div>
      <div><span>平均盈利</span><strong>{percent(metrics.avg_win_pct, 2, true)}</strong></div>
      <div><span>平均亏损</span><strong>{percent(metrics.avg_loss_pct, 2, true)}</strong></div>
    </div></details>
    {data.drawdown && data.drawdown.top_episodes.length > 0 && <details className="research-disclosure"><summary>主要回撤区间</summary><div className="research-episode-list">
      {data.drawdown.top_episodes.map((item) => <div key={`${item.peak_date}-${item.trough_date}`}><span>{shortDate(item.peak_date)} → {shortDate(item.trough_date)}</span><strong>{percent(item.depth_pct, 1)}</strong><span>{item.recovery_date ? `恢复 ${shortDate(item.recovery_date)}` : "尚未恢复"}</span></div>)}
    </div></details>}
    <BacktestTrades key={`${data.symbol}-${data.strategy}-${data.start}-${data.data_as_of}`} trades={data.trades} symbol={data.symbol} />
    {Object.keys(data.latest_indicators).length > 0 && <details className="research-disclosure"><summary>最新指标</summary><div className="research-indicators">{Object.entries(data.latest_indicators).map(([name, value]) => <div key={name}><span>{name}</span><strong>{number(value, 3)}</strong></div>)}</div></details>}
  </>;
}

function SingleResearch({ targetDate, refreshKey, onRetry }: { targetDate: string; refreshKey: number; onRetry: () => void }) {
  const [draft, setDraft] = useState(DEFAULT);
  const [submitted, setSubmitted] = useState(DEFAULT);
  const [formError, setFormError] = useState<string | null>(null);
  const [selectedStrategies, setSelectedStrategies] = useState(["weekly_macd_kdj", "turtle_trading", "donchian_breakout"]);
  const [compareRequest, setCompareRequest] = useState<string[] | null>(null);
  const config = useApiResource<ConfigurationResponse>("/api/v1/config", refreshKey);
  const backtestParams = new URLSearchParams({ symbol: submitted.symbol, strategy: submitted.strategy, years: String(submitted.years), date: targetDate });
  const backtest = useApiResource<SingleBacktestResponse>(`/api/v1/backtest/single?${backtestParams}`, refreshKey);
  const comparisonParams = new URLSearchParams({ symbol: submitted.symbol, years: String(submitted.years), date: targetDate });
  compareRequest?.forEach((strategy) => comparisonParams.append("strategy", strategy));
  const comparison = useApiResource<StrategyComparisonResponse>(compareRequest ? `/api/v1/research/strategy-comparison?${comparisonParams}` : null, refreshKey);

  function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const symbol = draft.symbol.trim().toUpperCase();
    if (!/^[A-Z0-9^._-]{1,20}$/.test(symbol)) {
      setFormError("请输入有效的标的代码");
      return;
    }
    setFormError(null);
    setSubmitted({ ...draft, symbol });
    setCompareRequest(null);
    setSelectedStrategies((current) => current.includes(draft.strategy) ? current : [draft.strategy, ...current]);
  }

  const strategies = config.data?.strategy_names ?? [draft.strategy];
  const watchlist = config.data?.watchlist ?? [];
  const compareOptions = strategies.filter((name) => selectedStrategies.includes(name));

  return <>
    <section className="workspace-section research-primary" aria-label="单标回测">
      <SectionHeader title="单标回测" subtitle="策略历史表现" />
      <form className="research-form" onSubmit={run}>
        <label><span>标的</span><div className="research-symbol-input"><Search size={15} aria-hidden="true" /><input type="text" value={draft.symbol} maxLength={20} list="research-symbols" aria-label="回测标的" onChange={(event) => setDraft({ ...draft, symbol: event.target.value.toUpperCase() })} /></div></label>
        <datalist id="research-symbols">{watchlist.map((item) => <option value={item.symbol} key={item.symbol}>{item.name}</option>)}</datalist>
        <label><span>策略</span><select value={draft.strategy} aria-label="回测策略" onChange={(event) => setDraft({ ...draft, strategy: event.target.value })}>{strategies.map((name) => <option value={name} key={name}>{name}</option>)}</select></label>
        <label><span>区间</span><select value={draft.years} aria-label="回测区间" onChange={(event) => setDraft({ ...draft, years: Number(event.target.value) })}>{[1, 2, 3, 4, 5, 7, 10].map((years) => <option value={years} key={years}>{years} 年</option>)}</select></label>
        <button type="submit" className="primary-button"><Play size={15} fill="currentColor" aria-hidden="true" />运行回测</button>
      </form>
      {formError && <p className="research-form-error" role="alert">{formError}</p>}
      {config.error && <p className="research-form-error" role="alert">策略列表不可用：{config.error}</p>}
      {backtest.loading ? <LoadingBlock rows={4} /> : backtest.error || !backtest.data ? <ErrorBlock message={backtest.error ?? "回测不可用"} onRetry={onRetry} /> : <BacktestResult data={backtest.data} />}
    </section>
    <section className="workspace-section" aria-label="策略对照">
      <SectionHeader title="策略对照" subtitle={submitted.symbol} />
      <div className="research-compare-controls">
        <div className="research-checks" role="group" aria-label="对照策略">
          {strategies.map((name) => <label key={name}><input type="checkbox" checked={selectedStrategies.includes(name)} onChange={(event) => setSelectedStrategies((current) => event.target.checked ? [...current, name] : current.filter((item) => item !== name))} /><span>{name}</span></label>)}
        </div>
        <button type="button" className="secondary-button" disabled={compareOptions.length === 0} onClick={() => setCompareRequest(compareOptions)}><BarChart3 size={15} aria-hidden="true" />比较策略</button>
      </div>
      {comparison.loading ? <LoadingBlock rows={3} /> : comparison.error ? <ErrorBlock message={comparison.error} onRetry={onRetry} /> : comparison.data ? <>
        {comparison.data.rows.length ? <div className="research-comparison-list">
          <div className="research-comparison-grid research-comparison-head" aria-hidden="true"><span>策略</span><span>夏普</span><span>总收益</span><span>最大回撤</span><span>胜率</span><span>交易</span><span>数据截至</span></div>
          {comparison.data.rows.map((row) => <div className="research-comparison-grid research-comparison-row" key={row.strategy}>
            <strong>{row.strategy}</strong><span>{number(row.sharpe_ratio, 2)}</span><span><ToneValue tone={signedTone(row.total_return_pct)}>{percent(row.total_return_pct, 1, true)}</ToneValue></span><span>{percent(row.max_drawdown_pct, 1)}</span><span>{percent(row.win_rate_pct, 1)}</span><span>{row.total_trades}</span><span>{shortDate(row.data_as_of)}</span>
          </div>)}
        </div> : <EmptyState title="没有可比较的结果" />}
        <ErrorsNotice errors={comparison.data.errors} />
      </> : null}
    </section>
  </>;
}

export default function ResearchPage(props: { targetDate: string; refreshKey: number; onRetry: () => void }) {
  const path = window.location.pathname.replace(/\/$/, "");
  const history = path === "/research/signals";
  const views = [
    ["/research/catalog","研究目录",ResearchCatalog],
    ["/research/briefings","每日简报",Briefings],
    ["/research/evidence","研究证据",Evidence],
    ["/research/coverage","宏观与行业",Coverage],
    ["/research/company","公司深研",Company],
    ["/research/opportunities","机会池",Opportunities],
    ["/research/execution","交易执行",Execution],
    ["/research/reviews","认知复盘",ReviewPage],
    ["/research/knowledge","个人知识库",KnowledgePage],
    ["/research","单标回测",SingleResearch],
    ["/research/portfolio","组合回测",PortfolioResearch],
    ["/research/signals","历史信号",SignalHistory],
    ["/research/forward","信号有效性",ForwardReturns],
    ["/research/analog","历史相似行情",Analog],
    ["/research/cards","真实持仓复盘卡",DecisionCards],
    ["/research/brinson","Brinson 归因",Brinson],
    ["/research/factors","因子归因",Factors],
    ["/research/monte-carlo","蒙特卡洛",MonteCarlo],
  ] as const;
  const [active,,View] = views.find(([href])=>href===path) ?? views.find(([href])=>href==="/research")!;
  return <main className="main-content research-content">
    <ViewNav title="研究" tabs={Object.fromEntries(views.map(([href,title])=>[href,title]))} active={active} date={props.targetDate}
      note={history ? "截至当前" : undefined}/>
    <Suspense fallback={<LoadingBlock rows={5}/>}>
      <View {...props}/>
    </Suspense>
  </main>;
}
