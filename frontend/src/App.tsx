import { lazy, useEffect, useState } from "react";
import { Activity, ChartNoAxesCombined, LayoutDashboard, RefreshCw, Search, Settings, ShieldCheck, Wallet } from "lucide-react";
import { useApiResource } from "./api";
import { localToday } from "./format";
import type { DecisionSummary, MarketState, PositionsResponse, SignalsResponse } from "./types";
import MarketSection from "./today/MarketSection";
import PositionsSection from "./today/PositionsSection";
import { ProximitySection, SignalsSection } from "./today/SignalsSection";
import SummaryBand from "./today/SummaryBand";

import PageBoundary from "./components/PageBoundary";

const HoldingsPage = lazy(() => import("./holdings/HoldingsPage"));
const SettingsPage = lazy(() => import("./settings/SettingsPage"));
const RiskPage = lazy(() => import("./risk/RiskPage"));
const PerformancePage = lazy(() => import("./performance/PerformancePage"));
const ResearchPage = lazy(() => import("./research/ResearchPage"));

const pages = [
  { path: "/", title: "今日", icon: LayoutDashboard, component: null, dated: true },
  { path: "/holdings", title: "真实持仓", icon: Wallet, component: HoldingsPage, dated: false },
  { path: "/research", title: "研究", icon: Search, component: ResearchPage, dated: true },
  { path: "/performance", title: "绩效", icon: ChartNoAxesCombined, component: PerformancePage, dated: true },
  { path: "/risk", title: "风控", icon: ShieldCheck, component: RiskPage, dated: true },
  { path: "/settings", title: "设置", icon: Settings, component: SettingsPage, dated: false },
];

export default function App() {
  const path = window.location.pathname.replace(/\/$/, "");
  const today = ["/research/briefings","/research/evidence","/research/coverage","/research/company","/research/opportunities"].includes(path)
    ? new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Singapore"}).format(new Date())
    : localToday();
  const [targetDate, setTargetDate] = useState(() => {
    const candidate = new URLSearchParams(window.location.search).get("date");
    return candidate && /^\d{4}-\d{2}-\d{2}$/.test(candidate)
      && !Number.isNaN(new Date(`${candidate}T00:00:00`).getTime()) && candidate <= today
      ? candidate : today;
  });
  const [refreshKey, setRefreshKey] = useState(0);

  const page = pages.find(item => path === item.path || path.startsWith(item.path + "/")) ?? pages[0];
  const Page = page.component;
  const isToday = !Page;
  const dateParam = `date=${encodeURIComponent(targetDate)}`;
  const summary = useApiResource<DecisionSummary>(!isToday ? null : `/api/v1/decision-summary?${dateParam}`, refreshKey);
  const market = useApiResource<MarketState>(!isToday ? null : `/api/v1/market-state?${dateParam}`, refreshKey);
  const signals = useApiResource<SignalsResponse>(!isToday ? null : `/api/v1/signals?${dateParam}`, refreshKey);
  const positions = useApiResource<PositionsResponse>(!isToday ? null : `/api/v1/position-watch?${dateParam}`, refreshKey);
  const refresh = () => setRefreshKey((current) => current + 1);
  useEffect(() => {
    const url = new URL(window.location.href);
    if (targetDate === today) url.searchParams.delete("date");
    else url.searchParams.set("date", targetDate);
    window.history.replaceState(null, "", url);
  }, [targetDate]);
  useEffect(() => { document.title = "TraderBridge | " + page.title; }, [page]);
  const isLoading = summary.loading || market.loading || signals.loading || positions.loading;
  const navDate = targetDate === today ? "" : `?${dateParam}`;

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="header-inner">
          <div className="brand"><span className="brand-mark"><Activity size={21} strokeWidth={2.3} aria-hidden="true" /></span><strong>TraderBridge</strong></div>
          <nav className="main-nav" aria-label="主导航">
            {pages.map(item => <a key={item.path} href={item.path + navDate}
              aria-current={page === item ? "page" : undefined}><item.icon size={16} aria-hidden="true"/>{item.title}</a>)}
          </nav>
          <div className="header-controls">
            {page.dated && !["/risk", "/risk/report", "/performance/decisions", "/research/signals", "/research/execution", "/research/reviews", "/research/knowledge"].includes(path) && <label className="date-control" title="选择分析日期"><span>分析日期</span>
              <input type="date" value={targetDate} max={today} onChange={(event) => event.target.value && setTargetDate(event.target.value)} aria-label="分析日期" />
            </label>}
            <button type="button" className={`icon-button refresh-button${isLoading ? " is-loading" : ""}`} onClick={refresh} title="刷新全部数据" aria-label="刷新全部数据" aria-busy={isLoading}><RefreshCw size={18} aria-hidden="true" /></button>
          </div>
        </div>
      </header>
      {Page ? <PageBoundary>
        <Page targetDate={targetDate} refreshKey={refreshKey} onRetry={refresh} />
      </PageBoundary> :
        <main className="main-content today-content">
          <h1 className="visually-hidden">今日</h1>
          <SummaryBand data={summary.data} loading={summary.loading} error={summary.error} onRetry={refresh} />
          <MarketSection data={market.data} loading={market.loading} error={market.error} onRetry={refresh} />
          <SignalsSection data={signals.data} loading={signals.loading} error={signals.error} onRetry={refresh} />
          <div className="watch-columns">
            <ProximitySection data={signals.data} loading={signals.loading} error={signals.error} onRetry={refresh} />
            <PositionsSection data={positions.data} loading={positions.loading} error={positions.error} onRetry={refresh} />
          </div>
        </main>}
    </div>
  );
}
