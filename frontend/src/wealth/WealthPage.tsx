import { loadView } from "../components/loadView";
import WorkspaceHeader from "../components/WorkspaceHeader";
import ResearchFocus from "./ResearchFocus";
import { ReturnsPanel, useReturns } from "./Returns";
import { useEffect, useRef, useState } from "react";
import { postLocal, useApiResource } from "../api";
import { Account, Book, Item, kinds, Plan, PlanEditor, targets } from "./PlanEditor";
import "./wealth.css";
const ContributionPanel = loadView(() => import("./ContributionPanel"));
const ExposurePanel = loadView(() => import("./ExposurePanel"));
const VixPanel = loadView(() => import("./VixPanel"));
const BudgetPanel = loadView(() => import("./BudgetPanel"));

type Amount = string|null;
type Result = {
  base:Amount; day:Amount; issues:string[]; gross:Amount; debt:Amount; net:Amount;
  investable:Amount; liquidity:Amount; allocation:Record<string,string>;
  lines:(Item & {value:Amount;weight:Amount;eligible:boolean})[];
  goals:Record<string,Plan["goals"][string] & {progress:Amount;gap:Amount;liquid_gap:Amount}>;
};
type Snapshot = {close_day?:string;settings_day?:string;result:Result;accounts:Account[];plan:Plan|null;version:number;saved_at:string};
const fmt = (v:Amount)=>v==null?"—":Number(v).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2});
const pct = (v:Amount|number)=>v==null?"—":(Number(v)*100).toFixed(1)+"%";
const colors = ["#08796e","#506fc1","#b56b28","#8661b0"];

function Metric({label,value,hint}:{label:string;value:string;hint:string}) {
  return <section><h2>{label}</h2><strong>{value}</strong><small>{hint}</small></section>;
}

function Dashboard({r}:{r:Result}) {
  const returns=useReturns();
  let end=0;
  const groups = Object.entries(r.allocation).filter(([,v])=>Number(v)>0).map(([k,v],i)=>{
    const start=end, share=Number(v)/Number(r.gross);
    end+=share*100;
    return {name:k==="security"?"证券":k==="cash"?"现金":kinds[k],share,color:colors[i],stop:colors[i]+" "+start+"% "+end+"%"};
  });
  return <>
    <div className="wealth-metrics">
      <Metric label={"净资产 · "+(r.base??"待设币种")} value={fmt(r.net)} hint={r.net==null?"估值待补全":"总资产 "+fmt(r.gross)+" − 负债 "+fmt(r.debt)}/>
      <Metric label="投资账户 · 时间加权收益" value={returns.data?.metrics?.twr==null?"—":(returns.data.metrics.twr*100).toFixed(2)+"%"} hint={returns.range}/>
      <Metric label="风险敞口" value={Number(r.gross)>0?pct(Number(r.allocation.security??0)/Number(r.gross)):"—"} hint="证券市值 / 总资产"/>
      <Metric label="证券市值" value={r.gross==null?"—":fmt(r.allocation.security??"0")} hint="按各账户持仓数量合并"/>
      <Metric label="现金余额" value={r.gross==null?"—":fmt(r.allocation.cash??"0")} hint="账户正余额及已登记的账外现金"/>
      <Metric label="可投资资产" value={fmt(r.investable)} hint="已扣除负债及生活预留"/>
    </div>
    <div className="w-charts">
      <ReturnsPanel state={returns}/>
      <section><h2>资产配置</h2>{groups.length?<div className="w-donut">
        <div aria-hidden style={{background:"conic-gradient("+groups.map(g=>g.stop).join(",")+")"}}/>
        <div>{groups.map(g=><p key={g.name}><span style={{color:g.color}}>● </span>{g.name}　{pct(g.share)}</p>)}</div>
      </div>:<div className="w-empty">暂无完整的资产权重</div>}</section>
    </div>
    <ResearchFocus/>
    <div className="w-pair"><section><h2>每日投资简报</h2><p>08:00 / 14:00　<a href="/research/briefings">查看与导入 ↗</a></p></section>
      <section><h2>投资复盘</h2><p>决策与结果验证　<a href="/research/reviews">查看机会复盘 ↗</a></p></section></div>
  </>;
}

function Strategy({r,plan,accounts}:{r:Result;plan:Plan|null;accounts:Account[]}) {
  const [filter,setFilter]=useState("");
  return <>
    <div className="w-grid">
      <Metric label="个人净资产" value={fmt(r.net)} hint={"总资产 "+fmt(r.gross)+" − 负债 "+fmt(r.debt)}/>
      <Metric label="可投资资产" value={fmt(r.investable)} hint="可投资范围资产 − 全部负债 − 生活预留"/>
      <Metric label="流动性" value={fmt(r.liquidity)} hint={"可用现金已扣生活预留 "+fmt(plan?.reserve??null)}/>
    </div>
    <div className="w-grid">{Object.entries(targets).map(([k,title])=>{
      const g=r.goals[k];
      return <section key={k}><h2>{title}</h2>{g?<>
        <strong>{pct(g.progress)}</strong>
        {g.progress!=null && <progress aria-label={title} value={Math.min(1,Math.max(0,Number(g.progress)))}/>}
        <p>{g.deadline} · 目标 {fmt(g.target)}</p><p>资金缺口 {fmt(g.gap)}<br/>预计追加 {fmt(g.contribution)}</p>
        <small>流动性要求 {fmt(g.liquidity)} · 缺口 {fmt(g.liquid_gap)}</small>
      </>:<p>尚未设定</p>}</section>;
    })}</div>
    <section><div className="w-row"><h2>资产明细</h2>
      <select value={filter} aria-label="筛选账户" onChange={e=>setFilter(e.target.value)}>
        <option value="">全部账户</option>{accounts.map(a=><option key={a.id} value={a.id}>{a.alias}</option>)}<option value="other">账外项目</option>
      </select></div><p>权重按全部资产计算，负债单列。展开项目可查看原币数量与估值来源。</p>
      {accounts.map(a=><small key={a.id}>{a.alias} · {a.broker} · {{invest:"可投资",personal:"个人自用"}[plan?.scope[a.id]??""]??"待确认"}　</small>)}
      {!r.lines.some(l=>!filter||filter===(l.account_id??"other")) && <p>暂无明细</p>}
      {r.lines.map((l,i)=>{
        if(filter && filter!==(l.account_id??"other")) return null;
        const price=l.kind==="security"?plan?.prices[l.name]:null, rate=plan?.rates[l.currency];
        return <details key={i}><summary>{accounts.find(a=>a.id===l.account_id)?.alias??"账外"} · {l.name}　
          {l.kind==="debt"?"负债 −":""}{fmt(l.value)}　{pct(l.weight)}</summary>
          <p>{l.quantity} {l.kind==="security"?"份":l.currency} · {l.kind==="debt"?"全额扣除":l.eligible?"计入可投资范围":"未计入可投资范围"}</p>
          {l.kind==="security" && <p>原币单价 · {price?[price.value,l.currency,price.day,price.source].join(" "):"缺失"}</p>}
          {l.currency!==r.base && <p>{l.currency} / {r.base} · {rate?[rate.value,rate.day,rate.source].join(" "):"缺失"}</p>}
        </details>;
      })}
    </section>
  </>;
}

export default function WealthPage() {
  const [refresh,reload]=useState(0);
  const [version,history]=useState(0);
  const [view,show]=useState<"home"|"strategy"|"edit"|"preview"|"budget"|"exposure"|"vix"|"contribution">("home");
  const [draft,edit]=useState<Plan|null>(null);
  const [preview,review]=useState<{result:Result;token:string}|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,report]=useState("");
  const title=useRef<HTMLHeadingElement>(null);
  const live=useApiResource<Book & Snapshot>("/api/v1/accounts/wealth?automatic=true",refresh);
  const prior=useApiResource<Snapshot>(version?"/api/v1/accounts/wealth?version="+version:null,refresh);
  const book=live.data;
  const data=version?prior.data:book;
  const r=view==="preview"?preview?.result:data?.result;
  useEffect(()=>{title.current?.focus(); window.scrollTo(0,0)},[view,version]);
  function navigate(strategy:boolean) {
    show(strategy?"strategy":"home"); history(0); report("");
  }
  async function save(plan?:Plan) {
    setBusy(true); report("");
    try {
      if(plan) {
        const response=await postLocal<{result:Result;token:string}>("accounts/wealth/preview",{revision:book?.revision,plan});
        edit(plan);review(response);show("preview");
      } else {
        await postLocal("accounts/wealth/confirm",{token:preview?.token});
        review(null);navigate(true);reload(n=>n+1);
      }
    } catch(e) {report(e instanceof Error?e.message:"操作失败")}
    finally {setBusy(false)}
  }
  const date = new URLSearchParams(location.search).get("date");
  return <div className="app-shell">
    <WorkspaceHeader path="/wealth" section="/wealth" suffix={date ? "?date=" + encodeURIComponent(date) : ""}>
      {(view==="home" || view==="strategy") && !version && <div className="header-controls">
        <button type="button" className="wealth-refresh" disabled={busy || live.loading || prior.loading}
          onClick={()=>reload(n=>n+1)}>刷新估值</button>
      </div>}
    </WorkspaceHeader>
    <div className="pios">
    <main>
      <nav aria-label="投资总览导航" className="wealth-nav">
        <button disabled={busy} aria-current={view==="home"?"page":undefined} onClick={()=>navigate(false)}>全局仪表盘</button>
        <button disabled={busy} aria-current={view!=="home"?"page":undefined} onClick={()=>navigate(true)}>财富战略</button>
        <a href="/research/catalog">投资研究</a><a href="/research/opportunities">投资决策</a>
        <a href="/research/execution">交易执行</a><a href="/research/reviews">认知复盘</a>
        <a href="/research/knowledge">个人知识库</a>
      </nav>
      <div className="w-row"><div><h1 ref={title} tabIndex={-1}>{{home:"投资总览",vix:"VIX 与逆周期仓位",contribution:"风险贡献",budget:"组合风险预算",exposure:"ETF 穿透",strategy:"财富战略",edit:"管理资产与目标",preview:"核对估值与目标"}[view]}</h1>
        {r && view!=="vix" && view!=="contribution" && view!=="budget" && view!=="exposure" && view!=="edit" && <small>{version||view==="preview"?"手工估值 · "+r.day+" · "+r.base:"已登记资产 · 自动估值 · "+r.base}{view==="preview"?" · 尚未保存":version?" · 历史快照 V"+version:book?.version?" · 沿用方案 V"+book.version+"（"+book.settings_day+"）":""}</small>}</div>
        {view==="home" && <button className="w-primary" onClick={()=>navigate(true)}>财富战略 →</button>}
        {view==="strategy" && book && !version && !!book.accounts.length && <button className="w-primary" onClick={()=>{edit(book.plan);show("edit")}}>管理资产与目标</button>}
      </div>
      {view==="strategy" && <div className="w-actions">
        {!version && <button onClick={()=>show("vix")}>VIX 与逆周期仓位 →</button>}
        {!version && <button onClick={()=>show("contribution")}>风险贡献 →</button>}
        {!version && <button className="budget-link" onClick={()=>show("budget")}>组合风险预算 →</button>}
        {!!book?.version && <button onClick={()=>show("exposure")}>ETF 穿透 →</button>}
        {!!book?.version && <select aria-label="历史版本" value={version} onChange={e=>history(Number(e.target.value))}>
          <option value={0}>当前账本</option>{Array.from({length:book.version},(_,i)=><option key={i} value={book.version-i}>快照 V{book.version-i}</option>)}</select>}
        {version>0 && data && <small>保存于 {data.saved_at} UTC</small>}</div>}
      {(live.loading||prior.loading) && <p role="status">正在读取账本…</p>}
      {(live.error||prior.error) && <p role="alert">{live.error||prior.error} <button onClick={()=>reload(n=>n+1)}>重试</button></p>}
      {view==="home" && <VixPanel open={()=>show("vix")}/>}
      {view==="vix"?<VixPanel back={()=>navigate(true)} budget={()=>show("budget")}/>:
       view==="contribution"?<ContributionPanel back={()=>navigate(true)} budget={()=>show("budget")}/>:
       view==="exposure" && book?<ExposurePanel version={version||book.version} back={()=>show("strategy")}/>:
       view==="budget"?<BudgetPanel back={()=>navigate(true)}/>:data && book && r && (view==="edit"?
        <PlanEditor book={book} draft={draft} submit={save} cancel={()=>navigate(true)} busy={busy}/>:
        <>
          {!version && view!=="preview" && <>
            <div className="w-actions">
              <a href="/holdings">真实持仓 ↗</a><a href="/holdings?view=funds">资金与负债 ↗</a>
              <small>最新流水 {book.last_day||"暂无"} · 最近美股收盘 {book.close_day}</small>
            </div>
            <small>按账户和币种抵扣负债，负现金列为融资借贷。{book.version?"账外项目沿用已保存金额。":"账户默认可投资，尚未核对账外资产。"}风险预算需单独确认方案。</small>
          </>}
          {!!r.issues.length && <details className="w-warning" open><summary>估值未完成 · {r.issues.length} 项待核对</summary>
            {r.issues.map(t=><p key={t}>{t}</p>)}{!version && view!=="preview" && book.accounts.length>0 &&
              <button onClick={()=>{edit(book.plan);show("edit")}}>核对用途、价格与汇率</button>}</details>}
          {view==="home"?<Dashboard r={r}/>:<Strategy key={version} r={r} accounts={data.accounts} plan={view==="preview"?draft:data.plan}/>}
          {view==="preview" && <div className="w-actions">
            <button disabled={busy} className="w-primary" onClick={()=>save()}>{r.issues.length?"保存未完整方案":"确认保存"}</button>
            <button disabled={busy} onClick={()=>show("edit")}>返回修改</button></div>}
        </>)}
      {error && <p role="alert">{error}</p>}
    </main>
    </div>
  </div>;
}
