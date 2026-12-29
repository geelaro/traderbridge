import { loadView } from "../components/loadView";
import { ShieldAlert, ShieldCheck } from "lucide-react";
import "./alerts.css";
import type { ViewProps } from "../components/AnalysisView";
import ViewNav from "../components/ViewNav";
import { useState } from "react";
import { useApiResource } from "../api";
import { ErrorBlock, LoadingBlock, SectionHeader } from "../components/Shared";
import { Metrics, Records } from "../components/Records";
const WhatIf = loadView(() => import("./WhatIf"));
const RiskAnalytics = loadView(() => import("./RiskAnalytics"));
const RiskReport = loadView(() => import("./RiskReport"));

type Alert = {ts:string; alert_type:string; payload:unknown};
type History = {total:number; by_type:Record<string,number>; by_day:Record<string,number>; items:Alert[]};
type Status = {active:boolean; reason:string; triggered_at:string; history:Alert[]};
const labels:Record<string,string> = {
  risk_light:"风险灯变化", vix_spike:"VIX 异动", position_stop:"策略持仓止损预警",
  kill_switch:"紧急停止", kill_switch_reset:"紧急停止重置"
};

function Timeline({rows}:{rows:Alert[]}) {
  return <Records headers={["时间","类型","告警内容"]} empty="该区间暂无告警" rows={rows} renderRow={row=>[
    row.ts.replace("T"," ").slice(0,19),labels[row.alert_type] ?? row.alert_type,
    <details><summary>查看详情</summary><pre>{JSON.stringify(row.payload,null,2)}</pre></details>
  ]} />;
}

export default function RiskPage(props:ViewProps) {
  const {refreshKey,onRetry,targetDate} = props;
  const path = window.location.pathname.replace(/\/$/,"");
  const dated = path === "/risk/analytics" || path === "/risk/what-if";
  const tabs = {"/risk":"告警与状态","/risk/analytics":"风险量化","/risk/what-if":"What-If","/risk/report":"综合报告"};
  return <main className="main-content">
    <ViewNav title="风控" tabs={tabs} active={path} date={targetDate} note={dated ? undefined : "截至当前"}/>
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
  const StatusIcon = status.data?.active ? ShieldAlert : ShieldCheck;
  return <>

    <SectionHeader title="紧急停止" subtitle="Kill Switch" />
    {status.loading ? <LoadingBlock rows={1}/> : !status.data ? <ErrorBlock message={status.error ?? "状态未知"} onRetry={onRetry}/> :
      <>
        <div className={"summary-band stop-status " + (status.data.active ? "summary-red":"summary-green")}>
          <div className="summary-main"><strong className={status.data.active ? "tone-text-red":"tone-text-green"}>
            <StatusIcon size={21} aria-hidden/>{status.data.active ? "已触发":"未触发"}</strong>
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
        <AlertHistory key={params.toString()} data={data}/>}
    </section>
  </>;
}

function AlertHistory({data}:{data:History}) {
  const [day,select] = useState("");
  const dates = Object.entries(data.by_day).sort(([a],[b])=>b.localeCompare(a));
  const max = Math.max(1,...dates.map(([,n])=>n));
  const current = day && data.by_day[day] ? day : "";
  const rows = current ? data.items.filter(row=>row.ts.slice(0,10)===current) : data.items;
  if (!data.total) return <Timeline rows={[]}/>;
  return <>
    <Metrics items={Object.fromEntries(Object.entries(data.by_type).map(([k,v])=>[labels[k] ?? k,v]))}/>
    <div className="alert-explorer">
      <section>
        <div className="alert-heading">
          <h3>按日查看</h3>
          <button className="text-command" aria-pressed={!current} onClick={()=>select("")}>全部日期</button>
        </div>
        <div className="alert-days">
          {dates.map(([date,n])=><button key={date} aria-pressed={date===current}
            onClick={()=>select(date===current?"":date)}>
            <time dateTime={date}>{date}</time>
            <span className="alert-meter" aria-hidden><span style={{width:n/max*100+"%"}}/></span>
            <span>{n} 条</span>
          </button>)}
        </div>
      </section>
      <section>
        <div className="alert-heading">
          <h3>告警明细</h3>
          <span>{current ? current+" · "+rows.length+" 条" : "最近 "+rows.length+" 条"}</span>
        </div>
        {rows.length < (current ? data.by_day[current] : data.total) &&
          <p role="status">仅加载最近 {data.items.length} 条告警，当前明细不完整。</p>}
        {rows.length>0 && <Timeline key={current} rows={rows}/>}
      </section>
    </div>
  </>;
}
