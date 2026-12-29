import { FormEvent, useEffect, useRef, useState } from "react";
import { postLocal, useApiResource } from "../api";

const buckets: Record<string,string> = {core:"核心仓",active:"主动仓",reserve:"机会储备"};
const limits = {single:"单笔损失上限",portfolio:"组合损失上限",symbol:"单标的市值上限",
  industry:"单行业市值上限",factor:"单因子市值上限",liquidity:"净现金下限"};
type Tags = {bucket:string;industry:string;factors:string[]};
type Rule = Tags & {stress:string};
type Plan = Tags & {id:number;symbol:string;amount:string;loss:string;base:string;quote?:{value:string;day:string;source:string}};
type Usage = {name:string;current:string;pending:string;change:string;ceiling:string;left:string};
type Allocation = {key:string;target:string;weight:string;deviation:string;actual:string;pending:string;change:string;projected:string};
type Metric = {volatility:number;headroom:number|null;contribution:number|null;exceeded:boolean};
type Comparison = {
  symbol:string|null;cap:string|null;end?:string;sources?:string[];issues:string[];
  windows:{window:number;start:string;samples:number;before:Metric|null;after:Metric|null}[];
  balances?:{net_cash:string;stress:string;remaining:string;available:string}[];
};
type State = {
  version:number; revision:string; wealth_version:number; saved_at?:string; symbols:Record<string,string>;
  rules:null|{volatility_cap?:string;positions:Record<string,Rule>;targets:Record<string,string>;limits:Record<string,string>;basis:string};
  pending:Plan[];proposal:Plan|null;release:number|null;
  report:{comparison?:Comparison;issues:string[];allowed:boolean;investable:string|null;base:string;day:string;
    positions:Record<string,{value:string|null;invested:string|null}>;buckets:Allocation[];limits:Usage[]};
};
type Preview = State & {token:string};
function fmt(n:string|null, digits=6) {
  if (n==null) return "—";
  const value=Number(n);
  if (value!==0 && Math.abs(value)<10**(-digits)) return value.toExponential(2);
  return value.toLocaleString("zh-CN",{maximumFractionDigits:digits});
}
const percent={type:"number",min:0,max:100,step:"0.0001",required:true};
const money={type:"number",min:"0.000001",step:"0.000001",required:true};

function ExposureFields({id,item}:{id:string;item?:Tags}) {
  return <>
    <label>资金用途<select name={id+"bucket"} required defaultValue={item?.bucket??""}>
      <option value="" disabled>请选择</option><option value="core">核心仓</option><option value="active">主动仓</option>
    </select></label>
    <label>行业<input name={id+"industry"} required maxLength={60} defaultValue={item?.industry}/></label>
    <label>共同因子<input name={id+"factors"} required placeholder="多项用逗号分隔" defaultValue={item?.factors.join("，")}/></label>
  </>;
}

function Form({data,busy,submit,cancel}:{data:State;busy:boolean;submit:(body:object)=>void;cancel:()=>void}) {
  const {rules,report}=data;
  const [op,choose]=useState("rules");
  const [symbol,pick]=useState("");
  const positions=Object.entries(report.positions);
  const newAsset=symbol && !Object.hasOwn(report.positions,symbol);
  function preview(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form=new FormData(event.currentTarget);
    const get=(key:string)=>String(form.get(key)??"").trim();
    const tags=(id:string)=>({bucket:get(id+"bucket"),industry:get(id+"industry"),
      factors:get(id+"factors").split(/[,，]/).map(s=>s.trim()).filter(Boolean)});
    const fields=(group:Record<string,string>)=>Object.fromEntries(Object.keys(group).map(k=>[k,get(k)]));
    const proposal=op==="add"?{...tags("plan"),symbol,amount:get("amount"),loss:get("loss"),
      quote:newAsset?{value:get("price"),source:get("source"),day:get("day")}:null}:null;
    submit({revision:data.revision,checked:form.has("checked"),proposal,release:op==="release"?Number(get("release")):null,
      rules:{volatility_cap:op==="rules"?get("volatility_cap")||null:rules?.volatility_cap,basis:get("basis"),targets:fields(buckets),limits:fields(limits),
        positions:Object.fromEntries(positions.map(([s],i)=>[s,{...tags(i+"."),stress:get(i+".stress")}]))}});
  }
  return <form onSubmit={preview}><fieldset disabled={busy}>
    <section><h2>资金目标 · 合计 100%</h2>
      <p>按可投资资产计算。机会储备为扣除生活预留和全部负债后的净现金，目标偏离只提示。</p>
      <div className="w-grid">{Object.entries(buckets).map(([k,v])=>
        <label key={k}>{v} %<input {...percent} name={k} defaultValue={rules?.targets[k]}/></label>)}</div></section>
    <section><h2>组合限额 · 占可投资资产比例</h2>
      <p>损失按压力情景估计，市值按同一标的、行业和因子跨户合并。净现金下限约束计划后的可用资金。</p>
      <div className="w-grid">{Object.entries(limits).map(([k,v])=>
        <label key={k}>{v} %<input {...percent} name={k} defaultValue={rules?.limits[k]}/></label>)}</div>
      <label>年化波动率上限 %（选填）<input {...percent} required={false} min="0.0001" name="volatility_cap"
        key={op} disabled={op!=="rules"} defaultValue={rules?.volatility_cap} placeholder="留空关闭"/></label>
      <p>请通过「仅保存预算规则」单独确认上限。启用后，20 日或 60 日任一窗口超限或无法计算，将暂停新增占用。</p>
      <label>预算及压力情景依据<input required maxLength={300} name="basis" defaultValue={rules?.basis}/></label>
    </section>
    {!!positions.length && <section><h2>持仓分类与压力损失</h2><p>每项风险按合并市值 × 压力损失率计算。自用账户证券也纳入风险限制。</p>
      {positions.map(([s,pos],i)=><div key={s}><b>{s} · {fmt(pos.value)} {report.base}</b>
        <div className="w-grid"><ExposureFields id={i+"."} item={rules?.positions[s]}/>
          <label>压力损失率 %<input {...percent} min="0.0001" name={i+".stress"} defaultValue={rules?.positions[s]?.stress}/></label></div>
      </div>)}</section>}
    <section><h2>在途计划</h2><p>仅在本地预留预算。成交或计划取消后请手工释放，并核对账本，避免重复占用。</p>
      <label>本次操作<select name="op" value={op} onChange={e=>choose(e.target.value)}>
        <option value="rules">仅保存预算规则</option><option value="add">新增计划占用</option>
        {!!data.pending.length && <option value="release">释放在途计划</option>}</select></label>
      {op==="release" && <label>选择计划<select name="release" required defaultValue=""><option disabled value="">请选择</option>
        {data.pending.map(p=><option key={p.id} value={p.id}>#{p.id} · {p.symbol} · {p.amount} {p.base}</option>)}</select></label>}
      {op==="add" && <div className="w-grid">
        <label>观察标的<select required name="ticker" value={symbol} onChange={e=>pick(e.target.value)}><option disabled value="">请选择</option>
          {Object.keys(data.symbols).map(s=><option key={s}>{s}</option>)}</select></label>
        <ExposureFields key={symbol} id="plan" item={rules?.positions[symbol]}/>
        <label>占用金额 · {report.base}<input {...money} name="amount"/></label>
        <label>预计损失 · {report.base}<input {...money} name="loss"/></label>
        {newAsset && <div key={"quote"+symbol}><label>原币单价 · {data.symbols[symbol]}<input {...money} name="price"/></label>
          <label>报价日期<input required type="date" name="day"/></label>
          <label>报价来源<input required name="source" maxLength={60}/></label></div>}
      </div>}
    </section>
    <label><input type="checkbox" name="checked"/> 已核对持仓、压力情景、资金和在途计划</label>
    <div className="w-actions"><button className="w-primary">预览风险变化</button><button type="button" onClick={cancel}>取消</button></div>
  </fieldset></form>;
}

function RiskComparison({data:c,base}:{data:Comparison;base:string}) {
  const rate=(n?:number|null,unit="%")=>n==null?"—":fmt(String(n*100),4)+unit;
  return <section className="candidate-risk">
    <h2>{c.symbol?"候选仓位 · "+c.symbol:"动态风险预算"}</h2>
    <p>{c.cap?"年化波动率上限 "+c.cap+"%":"未启用波动率上限，仅供参考"} · 已计入在途计划</p>
    {c.symbol && <p>按计划全额投入，使用可投资净资产作为分母。净现金已扣除生活预留和负债，金额单位为 {base}。</p>}
    {!!(c.windows.length || c.balances) && <table>
      <thead><tr><th>指标</th>{c.symbol && <th>调整前</th>}<th>{c.symbol?"调整后":"当前"}</th></tr></thead>
      <tbody>
        {c.balances && (["net_cash","stress","remaining","available"] as const).map((key,i)=>
          <tr key={key}><th scope="row">{["净现金","压力损失","损失预算余量","可动用现金余量"][i]}</th>
            {c.balances!.map((v,j)=><td key={j} className={Number(v[key])<0?"over":""}>{fmt(v[key])}</td>)}</tr>)}
      </tbody>
        {c.windows.map(w=>{
          const sides=c.symbol?[w.before,w.after]:[w.after];
          return <tbody key={w.window}>
            <tr><th colSpan={sides.length+1}>{w.window} 日窗口 · {w.start} 起 · 有效样本 {w.samples}/{w.window}</th></tr>
            <tr><th scope="row">年化波动率</th>{sides.map((v,i)=>
              <td key={i} className={v?.exceeded?"over":""}>{rate(v?.volatility)}</td>)}</tr>
            {c.cap && <tr><th scope="row">余量（百分点）</th>{sides.map((v,i)=>
              <td key={i} className={v?.exceeded?"over":""}>{rate(v?.headroom,"")}</td>)}</tr>}
            {c.symbol && <tr><th scope="row">{c.symbol} 风险贡献占比</th>{sides.map((v,i)=>
              <td key={i}>{rate(v?.contribution)}</td>)}</tr>}
          </tbody>;
        })}
    </table>}
    {!c.cap && c.issues.map(s=><p key={s}>{s}</p>)}
    {c.end && <p>美元直接持仓 · ETF 按基金计算 · 收盘截至 {c.end} · {c.sources?.join("、") || "暂无行情"}。未持有或数据不足时显示 —。</p>}
  </section>;
}

function Report({data}:{data:State}) {
  const {report:r,rules,pending,proposal}=data;
  return <>
    {r.issues.length ? <section className="budget-block"><h2>暂停新增占用</h2>
      {r.issues.map((s,i)=><p key={i}>{s}</p>)}</section> : <p>本次预算检查通过 · 仍需人工决策</p>}
    {r.comparison && <RiskComparison data={r.comparison} base={r.base}/>}
    <div className="w-grid">{r.buckets.map(b=><section key={b.key}><h2>{buckets[b.key]} · 目标 {b.target}%</h2>
      <strong>{fmt(b.weight,2)}%</strong><small>实际 {fmt(b.actual)} <span className="budget-diff">· 偏离 {fmt(b.deviation,2)} 个百分点</span></small>
      <p>在途 {fmt(b.pending)}　新增 {fmt(b.change)}<br/>计划后 {fmt(b.projected,2)}%</p></section>)}</div>
    {rules && <section><h2>限额与占用 · {r.base}</h2><p>{rules.basis}</p>
      <div className="budget-caps">{Object.entries(limits).map(([k,v])=><small key={k}>{v} {rules.limits[k]}%</small>)}</div>
      <div className="budget-line budget-head">{["项目","限额","当前","在途","拟新增","剩余"].map(v=><span key={v}>{v}</span>)}</div>
      {r.limits.map(l=><div className="budget-line" key={l.name}><b>{l.name}</b>
        {[l.ceiling,l.current,l.pending,l.change,l.left].map((v,i)=><span key={i} className={i===4&&Number(v)<0?"over":""}>
          <small>{["限额","当前","在途","拟新增","剩余"][i]}</small>{fmt(v)}</span>)}</div>)}
      <p>剩余为限额扣除当前、在途和拟新增后的金额。压力损失为手工估计，实际损失可能受跳空和滑点影响。</p>
      <details><summary>分类与压力假设</summary>{Object.entries(rules.positions).map(([s,p])=>
        <p key={s}>{s} · {buckets[p.bucket]} · {p.industry} · {p.factors.join("、")} · 压力损失率 {p.stress}%</p>)}</details>
    </section>}
    <section><h2>计划明细</h2>{data.release && <p>本次释放 #{data.release}</p>}
      {!pending.length && !proposal && <p>暂无在途占用</p>}
      {[...pending,...(proposal&&!pending.some(p=>p.id===proposal.id)?[proposal]:[])].map(p=>
        <p key={p.id}>{proposal?.id===p.id?"本次新增":"在途"} #{p.id} · {p.symbol} · {buckets[p.bucket]} · {p.industry} · {p.factors.join("、")} · 占用 {fmt(p.amount)} {p.base} · 风险 {fmt(p.loss)}
          {p.quote && " · 单价 "+p.quote.value+" / "+p.quote.day+" / "+p.quote.source}</p>)}</section>
  </>;
}

export default function BudgetPanel({back}:{back:()=>void}) {
  const [version,setVersion]=useState(0);
  const [refresh,reload]=useState(0);
  const [busy,wait]=useState(false);
  const [editing,edit]=useState(false);
  const [error,fail]=useState("");
  const [preview,review]=useState<Preview|null>(null);
  const title=useRef<HTMLDivElement>(null);
  const live=useApiResource<State>("/api/v1/accounts/budget",refresh);
  const history=useApiResource<State>(version?"/api/v1/accounts/budget?version="+version:null,refresh);
  const data=preview??(version?history.data:live.data);
  useEffect(()=>{title.current?.focus();window.scrollTo(0,0)},[preview,version,editing]);
  async function save(body?:object) {
    wait(true);fail("");
    try {
      if(body) review(await postLocal<Preview>("accounts/budget/preview",body));
      else {
        await postLocal("accounts/budget/confirm",{token:preview?.token});
        review(null);edit(false);reload(n=>n+1);
      }
    } catch(e) {fail(e instanceof Error?e.message:"操作失败")}
    finally {wait(false)}
  }
  return <div className="budget" tabIndex={-1} ref={title}>
    <div className="w-actions"><button disabled={busy} onClick={back}>← 财富战略</button>
      {!editing && !!live.data?.version && <select aria-label="预算版本" value={version} onChange={e=>setVersion(Number(e.target.value))}>
        <option value={0}>当前预算</option>{Array.from({length:live.data.version},(_,i)=>
          <option value={live.data!.version-i} key={i}>预算 V{live.data!.version-i}</option>)}</select>}
      {!editing && !version && !!live.data?.wealth_version && <button className="w-primary" onClick={()=>edit(true)}>配置预算与计划</button>}</div>
    {(live.loading||history.loading) && <p role="status">正在核算组合…</p>}
    {(live.error||history.error) && <p role="alert">{live.error||history.error} <button onClick={()=>reload(n=>n+1)}>重试</button></p>}
    {data && <>
      <p>{preview?"待确认":version?"历史预算 V"+version+" · "+data.saved_at+" UTC":"当前预算 V"+data.version}
        {data.wealth_version?" · 财富方案 V"+data.wealth_version+" · "+data.report.day+" · 可投资资产 "+fmt(data.report.investable)+" "+data.report.base:" · 请先回到财富战略保存估值"}</p>
      {editing && live.data && <div hidden={!!preview}><Form data={live.data} busy={busy} submit={save} cancel={()=>{edit(false);fail("")}}/></div>}
      {(!editing || preview) && <Report data={data}/>}
      {preview?.release && live.data?.pending.filter(p=>p.id===preview.release).map(p=>
        <p key={p.id}>释放前请核对 · {p.symbol} · {buckets[p.bucket]} · 占用 {fmt(p.amount)} {p.base} · 风险 {fmt(p.loss)} {p.base}</p>)}
      {preview && <div className="w-actions"><button className="w-primary" disabled={busy||!!preview.proposal&&!preview.report.allowed} onClick={()=>save()}>
        {preview.proposal?"确认预留":preview.release?"确认释放":"确认保存规则"}</button>
        <button disabled={busy} onClick={()=>{review(null);fail("")}}>返回修改</button></div>}
    </>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
