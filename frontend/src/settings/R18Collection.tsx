import {useEffect, useRef, useState} from "react";
import {ArrowUpRight, CircleCheck, Clock3, Download, RefreshCw} from "lucide-react";
import {postLocal} from "../api";
import {ErrorBlock, LoadingBlock} from "../components/Shared";
import "./r18Collection.css";
import R18Review, {type Strategy} from "./R18Review";

type Last = {at:number; manual:boolean; outcome:string; capture:Record<string,string>};
type Watch = {checked_at:string; session:string|null; feeds:Record<string,string>;
  expected:number; complete:number; pairs:number; gaps:string[]; monitor:string};
type State = {enabled:boolean; active:boolean; revision:string; problem:string;
  running:boolean; watch:Watch|null; last:Last|null; interval:number; next_check:number|null; strategy:Strategy|null};
const path="config/r18";
const labels:Record<string,string> = {
  TIMELY:"按时收到", MISSING:"缺失", EARLY:"过早", LATE:"迟到", PENDING:"等待采集",
  NETWORK_ERROR:"网络异常", HTTP_ERROR:"来源异常", STALE:"行情过旧", INVALID:"格式异常",
  REDIRECT:"等待来源跳转", OBSERVED:"已收到",
};
const outcomes:Record<string,string> = {
  failed:"采集失败，请检查研究库和回执链", unchanged:"没有需要或可以补采的行情",
  stopped:"已停止", partial:"部分来源未能取得有效行情", collected:"已完成采集",
};
const stamp=(v:number|string)=>new Date(v).toLocaleString("zh-CN",{hour12:false});

export default function R18Collection() {
  const [data,setData]=useState<State|null>(null);
  const [error,setError]=useState("");
  const [busy,setBusy]=useState("");
  const version=useRef(0);
  async function refresh() {
    const id=++version.current;
    try {
      const r=await fetch("/api/v1/"+path,{cache:"no-store",redirect:"error"});
      const value=await r.json();
      if(!r.ok) throw new Error(value.detail || "无法获取采集状态");
      if(id===version.current) {setData(value);setError("")}
    } catch(e) {
      if(id===version.current) setError(e instanceof Error?e.message:"无法获取采集状态");
    }
  }
  useEffect(()=>{
    if(busy) return;
    void refresh();
    const timer=window.setInterval(()=>{if(!document.hidden) void refresh()},10000);
    return ()=>{window.clearInterval(timer);version.current++};
  },[busy]);
  const [notice,notify]=useState("");
  async function act(action:"enable"|"disable"|"collect") {
    if(!data||busy) return;
    version.current++;
    setBusy(action);notify("");setError("");
    try {
      const updated=await postLocal<State>(path,{action,revision:data.revision});
      setData(updated);
      if(action!=="collect") notify(updated.enabled?"已开启自动采集":"已关闭自动采集");
    } catch(e) {
      notify(e instanceof Error?e.message:"操作未完成，请刷新状态");
    } finally {setBusy("")}
  }
  if(!data) return error?<ErrorBlock message={error} onRetry={refresh}/>:<LoadingBlock/>;
  const {watch,last,enabled,active,running,problem}=data;
  const blocked=!!problem||!active||!!error;
  const state=problem?"需要核对":!active?"服务未启动":running||busy==="collect"?"采集中":enabled?"自动采集已开启":"仅手动采集";
  return <section className="sync-panel r18-settings">
    <header><h2>R18 前瞻行情采集</h2>
      <button onClick={refresh} disabled={!!busy}><RefreshCw size={15}/>刷新状态</button>
    </header>
    <p>采集 Cboe VIX 和 Yahoo SPY 的收盘行情，保存至独立研究档案。后台只核对已确认的观测，不连接券商。</p>
    {error && <ErrorBlock message={error} onRetry={refresh}/>}
    {problem && <p className="r18-problem" role="alert">{problem}</p>}
    <div className="sync-summary">
      <div><small>后端运行状态</small><strong>{state}</strong>
        {enabled&&!running&&active&&!problem&&<small>{data.next_check && data.next_check*1000>Date.now()?
          "下次检查 "+stamp(data.next_check*1000):"等待调度"}</small>}</div>
      <label>自动采集<input type="checkbox" role="switch" checked={enabled}
        disabled={!!busy||(!enabled&&blocked)} onChange={()=>act(enabled?"disable":"enable")}/></label>
    </div>
    <p>后端开启期间每 {data.interval/60} 分钟检查一次。美股收盘后 30 分钟、120 分钟和下次开盘前 60 分钟分批补采，只请求缺失的来源。</p>
    <div className="sync-feeds">{[["VIX","Cboe 波动率指数"],["SPY","标普 500 ETF"]].map(([symbol,name])=>{
      const code=watch?.feeds[symbol],ok=code==="TIMELY", Icon=ok?CircleCheck:Clock3;
      return <section key={symbol} className="sync-feed">
        <div className="sync-feed-heading"><h3>{symbol}</h3>
          <span data-state={ok?"complete":"waiting"}><Icon size={16}/>{code?labels[code]??code:"暂无记录"}</span></div>
        <p>{name} · {watch?.session??"等待首个交易日"}</p>
      </section>;
    })}</div>
    {watch && <p>最近核对 {stamp(watch.checked_at)}　双源齐全 {watch.complete}/{watch.expected} 日　相邻完整 {watch.pairs} 对</p>}
    {!!watch?.gaps.length && <p>近期缺口　{watch.gaps.join("、")}</p>}
    <div aria-live="polite">
      {last && <p className={["failed","partial"].includes(last.outcome)?"r18-problem":""}>
        {stamp(last.at*1000)} · {last.manual?"手动补采":"自动检查"} · {outcomes[last.outcome]}
        {Object.entries(last.capture).map(([k,v])=>"　"+k+" "+(labels[v]??v))}</p>}
      {notice && <p>{notice}</p>}
    </div>
    <footer>
      <button className="primary-button" disabled={blocked||!!busy||running} onClick={()=>act("collect")}>
        <Download size={16}/>{busy==="collect"?"补采中…":"手动补采"}</button>
      <a href="/research/r18">查看样本外验证 <ArrowUpRight size={15}/></a>
    </footer>
    <p>手动补采仅检查最近已收盘且尚未到下次开盘的交易日。同一来源一分钟内不重复请求，已错过的时点保留缺口。</p>
    {data.strategy&&<R18Review key={data.strategy.run_id+data.strategy.head+data.revision}
      strategy={data.strategy} revision={data.revision} blocked={blocked||!!busy}
      monitor={watch?.monitor} refresh={refresh}/>}
  </section>;
}
