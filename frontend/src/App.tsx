import { useEffect, useState } from "react";
import { Activity, CalendarDays, RefreshCw } from "lucide-react";
import { useApiResource } from "./api";
import { localToday, shortDate } from "./format";
import type { DecisionSummary, MarketState, PositionsResponse, SignalsResponse } from "./types";
import MarketSection from "./components/MarketSection";
import PositionsSection from "./components/PositionsSection";
import RiskPage from "./components/RiskPage";
import PerformancePage from "./components/PerformancePage";
import ResearchPage from "./components/ResearchPage";
import { ProximitySection, SignalsSection } from "./components/SignalsSection";
import SummaryBand from "./components/SummaryBand";

export default function App() {
  const [targetDate, setTargetDate] = useState(() => {
    const candidate = new URLSearchParams(window.location.search).get("date");
    return candidate && /^\d{4}-\d{2}-\d{2}$/.test(candidate)
      && !Number.isNaN(new Date(`${candidate}T00:00:00`).getTime()) && candidate <= localToday()
      ? candidate : localToday();
  });
  const [refreshKey, setRefreshKey] = useState(0);
  const isResearch = window.location.pathname.startsWith("/research");
  const isPerformance = window.location.pathname.startsWith("/performance");
  const isRisk = window.location.pathname.startsWith("/risk");
  const isToday = !isRisk && !isResearch && !isPerformance;
  const dateParam = `date=${encodeURIComponent(targetDate)}`;
  const summary = useApiResource<DecisionSummary>(!isToday ? null : `/api/v1/decision-summary?${dateParam}`, refreshKey);
  const market = useApiResource<MarketState>(!isToday ? null : `/api/v1/market-state?${dateParam}`, refreshKey);
  const signals = useApiResource<SignalsResponse>(!isToday ? null : `/api/v1/signals?${dateParam}`, refreshKey);
  const positions = useApiResource<PositionsResponse>(!isToday ? null : `/api/v1/position-watch?${dateParam}`, refreshKey);
  const refresh = () => setRefreshKey((current) => current + 1);
  useEffect(() => {
    const url = new URL(window.location.href);
    if (targetDate === localToday()) url.searchParams.delete("date");
    else url.searchParams.set("date", targetDate);
    window.history.replaceState(null, "", url);
  }, [targetDate]);
  useEffect(() => { document.title = `TraderBridge | ${isRisk ? "风控" : isPerformance ? "绩效" : isResearch ? "研究" : "今日"}`; }, [isResearch, isPerformance, isRisk]);
  const isLoading = summary.loading || market.loading || signals.loading || positions.loading;
  const navDate = targetDate === localToday() ? "" : `?${dateParam}`;

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="header-inner">
          <div className="brand"><span className="brand-mark"><Activity size={21} strokeWidth={2.3} aria-hidden="true" /></span><strong>TraderBridge</strong></div>
          <nav className="main-nav" aria-label="主导航">
            <a href={`/${navDate}`} aria-current={isToday ? "page" : undefined}>今日</a>
            <a href={`/research${navDate}`} aria-current={isResearch ? "page" : undefined}>研究</a>
            <a href={`/performance${navDate}`} aria-current={isPerformance ? "page" : undefined}>绩效</a>
            <a href={`/risk${navDate}`} aria-current={isRisk ? "page" : undefined}>风控</a>
          </nav>
          <div className="header-controls">
            {!isRisk && !window.location.pathname.replace(/\/$/, "").endsWith("/decisions") && <label className="date-control" title="选择分析日期"><CalendarDays size={17} aria-hidden="true" />
              <input type="date" value={targetDate} max={localToday()} onChange={(event) => event.target.value && setTargetDate(event.target.value)} aria-label="分析日期" />
            </label>}
            <button type="button" className={`icon-button refresh-button${isLoading ? " is-loading" : ""}`} onClick={refresh} title="刷新全部数据" aria-label="刷新全部数据" aria-busy={isLoading}><RefreshCw size={18} aria-hidden="true" /></button>
          </div>
        </div>
      </header>
      {isRisk ? <RiskPage refreshKey={refreshKey} onRetry={refresh} /> : isPerformance ? <PerformancePage targetDate={targetDate} refreshKey={refreshKey} onRetry={refresh} /> : isResearch ? <ResearchPage targetDate={targetDate} refreshKey={refreshKey} onRetry={refresh} /> :
        <main className="main-content">
          <div className="page-title-row"><h1>今日</h1><span className="page-date">{shortDate(targetDate)}</span></div>
          <SummaryBand data={summary.data} loading={summary.loading} error={summary.error} onRetry={refresh} />
          <MarketSection data={market.data} loading={market.loading} error={market.error} onRetry={refresh} />
          <SignalsSection data={signals.data} loading={signals.loading} error={signals.error} onRetry={refresh} />
          <ProximitySection data={signals.data} loading={signals.loading} error={signals.error} onRetry={refresh} />
          <PositionsSection data={positions.data} loading={positions.loading} error={positions.error} onRetry={refresh} />
        </main>}
    </div>
  );
}
