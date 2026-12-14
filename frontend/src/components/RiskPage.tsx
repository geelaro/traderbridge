import RiskReport from "./RiskReport";
import WhatIf from "./WhatIf";
import RiskAnalytics from "./RiskAnalytics";
import type { ViewProps } from "./AnalysisView";
import { localToday } from "../format";
import { useState } from "react";
import { useApiResource } from "../api";
import { ErrorBlock, LoadingBlock, SectionHeader } from "./Shared";
import { Metrics, Records } from "./Records";

type Alert = {ts:string; alert_type:string; payload:unknown};
type History = {total:number; by_type:Record<string,number>; by_day:Record<string,number>; items:Alert[]};
type Status = {active:boolean; reason:string; triggered_at:string; history:Alert[]};
const labels:Record<string,string> = {
  risk_light:"风险灯变化", vix_spike:"VIX 异动", position_stop:"持仓止损预警",
  kill_switch:"紧急停止", kill_switch_reset:"紧急停止重置"
};

function Timeline({rows}:{rows:Alert[]}) {
  return <Records headers={["时间","类型","告警内容"]} empty="该区间暂无告警" rows={rows.map(row=>[
    row.ts.replace("T"," ").slice(0,19),labels[row.alert_type] ?? row.alert_type,
    <details><summary>查看详情</summary><pre>{JSON.stringify(row.payload,null,2)}</pre></details>
  ])} />;
}

export default function RiskPage(props:ViewProps) {
  const {refreshKey,onRetry,targetDate} = props;
  const path = window.location.pathname.replace(/\/$/,"");
  const dated = path === "/risk/analytics" || path === "/risk/what-if";
  const suffix = targetDate===localToday() ? "" : "?date="+targetDate;
  const tabs = {"/risk":"告警与状态","/risk/analytics":"风险量化","/risk/what-if":"What-If","/risk/report":"综合报告"};
  return <main className="main-content">
    <div className="page-title-row"><h1>风控</h1><span className="page-date">{dated?targetDate:"截至当前"}</span></div>
    <nav className="research-nav" aria-label="风控分类">{Object.entries(tabs).map(([href,title])=>
      <a key={href} href={href+suffix} aria-current={path===href?"page":undefined}>{title}</a>)}</nav>
    {path === "/risk/report" ? <RiskReport {...props}/> : path === "/risk/what-if" ? <WhatIf {...props}/> : dated ? <RiskAnalytics {...props}/> : <Alerts refreshKey={refreshKey} onRetry={onRetry}/>}
  </main>;
}

function Alerts({refreshKey,onRetry}:Pick<ViewProps,"refreshKey"|"onRetry">) {
  const [days,setDays] = useState("30");
  const [kind,setKind] = useState("");
  const status = useApiResource<Status>("/api/v1/kill-switch/status",refreshKey);
  const params = new URLSearchParams({days,limit:"1000"});
  if (kind) params.set("alert_type",kind);
  const {data,loading,error} = useApiResource<History>("/api/v1/history/alerts?"+params,refreshKey);
  const max = Math.max(1,...Object.values(data?.by_day ?? {}));
  return <>

    <SectionHeader title="紧急停止" subtitle="Kill Switch" />
    {status.loading ? <LoadingBlock rows={1}/> : !status.data ? <ErrorBlock message={status.error ?? "状态未知"} onRetry={onRetry}/> :
      <>
        <div className={"summary-band " + (status.data.active ? "summary-red":"summary-green")}>
          <div className="summary-main"><strong className={status.data.active ? "tone-text-red":"tone-text-green"}>
            {status.data.active ? "已触发":"未触发"}</strong>
            {status.data.triggered_at && <div className="summary-context">触发时间 {status.data.triggered_at.replace("T"," ")}</div>}
            {status.data.reason && <div className="summary-context">{status.data.reason}</div>}
          </div>
          <details className="research-disclosure"><summary>近一年触发与重置记录（最近 20 条）</summary>
            <Timeline rows={status.data.history} />
          </details>
        </div>
      </>}
    <section className="workspace-section">
      <SectionHeader title="告警历史" subtitle={data ? data.total+" 条" : undefined}>
        <div className="trade-toolbar">
          <select aria-label="告警时间窗" value={days} onChange={e=>setDays(e.target.value)}>
            {[7,30,90,180,365].map(n=><option key={n} value={n}>近 {n} 天</option>)}</select>
          <select aria-label="告警类型" value={kind} onChange={e=>setKind(e.target.value)}>
            <option value="">全部类型</option>{Object.entries(labels).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
        </div>
      </SectionHeader>
      {loading ? <LoadingBlock/> : !data ? <ErrorBlock message={error ?? "告警不可用"} onRetry={onRetry}/> :
        <>
          {data.total > 0 && <>
            <Metrics items={Object.fromEntries(Object.entries(data.by_type).map(([k,v])=>[labels[k] ?? k,v]))} />
            <div className="attribution-list">{Object.entries(data.by_day).reverse().map(([date,n])=>
              <div key={date} className="attribution-row"><strong>{date}</strong>
                <span className="attribution-track"><span className="negative" style={{width:n/max*100+"%"}} /></span>
                <span>{n} 条</span></div>)}</div>
            <div className="research-result-heading"><strong>告警明细</strong><span>最近 {data.items.length} 条</span></div>
          </>}
          <Timeline rows={data.items} />
        </>}
    </section>
  </>;
}
