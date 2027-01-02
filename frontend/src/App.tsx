import { workspace } from "./components/researchTitles";
import { ConfigurationScope } from "./configuration";
import { loadView } from "./components/loadView";
import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import WorkspaceHeader from "./components/WorkspaceHeader";
import { useApiResource } from "./api";
import { localToday } from "./format";
import type { DecisionSummary, MarketState, PositionsResponse, SignalsResponse } from "./types";
import PageBoundary from "./components/PageBoundary";

const TodayPage = loadView(() => import("./today/TodayPage"));
const HoldingsPage = loadView(() => import("./holdings/HoldingsPage"));
const SettingsPage = loadView(() => import("./settings/SettingsPage"));
const RiskPage = loadView(() => import("./risk/RiskPage"));
const PerformancePage = loadView(() => import("./performance/PerformancePage"));
const ResearchPage = loadView(() => import("./research/ResearchPage"));

const pages = [
  { path: "/", title: "今日", component: null, dated: true },
  { path: "/holdings", title: "真实持仓", component: HoldingsPage, dated: false },
  { path: "/research", title: "研究", component: ResearchPage, dated: true },
  { path: "/performance", title: "绩效", component: PerformancePage, dated: true },
  { path: "/risk", title: "风控", component: RiskPage, dated: true },
  { path: "/settings", title: "设置", component: SettingsPage, dated: false },
];

export default function App() {
  const path = window.location.pathname.replace(/\/$/, "");
  const today = ["/research/briefings","/research/evidence","/research/coverage","/research/company","/research/studies","/research/opportunities"].includes(path)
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
  const refresh = useCallback(() => setRefreshKey(current => current + 1), []);
  useEffect(() => {
    const url = new URL(window.location.href);
    if (targetDate === today) url.searchParams.delete("date");
    else url.searchParams.set("date", targetDate);
    window.history.replaceState(history.state, "", url);
  }, [targetDate]);
  const title = page.path === "/research" || page.path === "/performance" ? workspace(path).title : page.title;
  useEffect(() => { document.title = "TraderBridge | " + title; }, [title]);
  const isLoading = summary.loading || market.loading || signals.loading || positions.loading;
  const navDate = targetDate === today ? "" : `?${dateParam}`;

  return (
    <ConfigurationScope refreshKey={refreshKey}>
    <div className="app-shell">
      <WorkspaceHeader path={path || "/"} section={page.path} suffix={navDate}>
          <div className="header-controls">
            {page.dated && !["/risk", "/risk/report", "/performance/decisions", "/research/signals", "/research/r18", "/research/execution", "/research/reviews", "/research/knowledge"].includes(path) && <label className="date-control" title="选择分析日期"><span>分析日期</span>
              <input type="date" value={targetDate} max={today} onChange={(event) => event.target.value && setTargetDate(event.target.value)} aria-label="分析日期" />
            </label>}
            <button type="button" className={`icon-button refresh-button${isLoading ? " is-loading" : ""}`} onClick={refresh} title="刷新全部数据" aria-label="刷新全部数据" aria-busy={isLoading}><RefreshCw size={18} aria-hidden="true" /></button>
          </div>
      </WorkspaceHeader>
      {Page ? <PageBoundary>
        <Page targetDate={targetDate} refreshKey={refreshKey} onRetry={refresh} />
      </PageBoundary> :
        <PageBoundary>
          <TodayPage summary={summary} market={market} signals={signals} positions={positions} refresh={refresh}/>
        </PageBoundary>}
    </div>
    </ConfigurationScope>
  );
}
