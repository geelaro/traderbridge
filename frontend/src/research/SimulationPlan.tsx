import { OpenOrder } from "./SimulationOrders";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { postLocal, useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import type { Account, Book } from "../wealth/PlanEditor";
import "./simulationPlan.css";

const root = "accounts/sim-plans";
const levels = [
  ["exit_price","止损"], ["support","支撑"], ["lower","入场下限"], ["entry","入场上限"], ["resistance","阻力"],
] as const;
type Terms = Record<typeof levels[number][0],string> & {
  account_id:string; risk_pct:string; cost:string; lot:number; invalidation:string;
};
type Snapshot = {
  terms:Terms; symbol:string; expires:string; budget_version:number;
  sizing:{quantity:number; cash_required:string; risk_budget:string; planned_loss:string};
};
type Plan = {order_ref:string|null;id:number; snapshot:Snapshot; recorded_at:string; checks:Check[]};
type Check = {recorded_at:string; snapshot:{
  status:"waiting"|"alert"|"blocked"; reason:string;
  observation:{price:string; observed_at:string; source:string};
}};
type Props = {decisionId:number; asset:string; horizon:string; wealthVersion:number; active:boolean};
const amount = (s:string) => s.includes(".") ? s.replace(/0+$/, "").replace(/\.$/, "") : s;
const stamp = (iso:string) => new Date(iso).toLocaleString("zh-CN",{timeZone:"Asia/Singapore",hour12:false});
const price = {type:"number", min:"0.000001", step:"0.000001", required:true};
const statusText = {blocked:"已拦截", waiting:"未触发", alert:"已触发"};
const failure = (e:unknown) => e instanceof Error ? e.message : "操作失败，请重试";

function Summary({snap,accounts}:{snap:Snapshot;accounts:Account[]}) {
  const {terms:t,sizing:s} = snap;
  const account = accounts.find(a=>a.id===t.account_id);
  return <>
    <strong>{snap.symbol} · 模拟多头 · {account?.alias ?? t.account_id}</strong>
    <p>有效至 {snap.expires} · 预算 V{snap.budget_version} · 风险比例 {t.risk_pct}% · 每手 {t.lot} 股 · 每股往返费用 {t.cost} 美元</p>
    <dl className="sim-totals">
      <div><dt>计划股数</dt><dd>{s.quantity.toLocaleString("zh-CN")} 股</dd></div>
      <div><dt>资金占用</dt><dd>{amount(s.cash_required)}</dd></div>
      <div><dt>计划损失</dt><dd>{amount(s.planned_loss)}</dd></div>
      <div><dt>共享风险上限</dt><dd>{amount(s.risk_budget)}</dd></div>
    </dl>
    <p>入场 {t.lower} – {t.entry} 美元 · 止损 {t.exit_price} · 支撑 {t.support} · 阻力 {t.resistance}</p>
    <p>逻辑失效条件 · {t.invalidation}</p>
  </>;
}

function Draft({accounts,decisionId,asset,horizon,refresh,rate}:Props & {rate?:string;accounts:Account[];refresh:()=>void}) {
  const [preview,setPreview] = useState<(Snapshot & {token:string})|null>(null);
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  useEffect(()=>{ if (preview) form.current?.scrollIntoView({block:"start"}); },[preview]);
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = new FormData(e.currentTarget);
    setError(""); setBusy(true);
    try {
      if (preview) {
        await postLocal(root+"/confirm",{token:preview.token});
        refresh();
      } else {
        setPreview(await postLocal<Snapshot & {token:string}>(root+"/preview",{
          ...Object.fromEntries(fields), lot:Number(fields.get("lot")),
          planned_quantity:fields.get("planned_quantity") ? Number(fields.get("planned_quantity")) : undefined,
          decision_id:decisionId, asset_id:asset, horizon,
        }));
      }
    } catch (err) {
      setError(failure(err)); setPreview(null);
    } finally { setBusy(false); }
  }
  if (!accounts.length) return <p>没有可用的投资账户，请先核对<a href="/wealth">财富估值</a>。</p>;
  return <form onSubmit={submit} ref={form}>
    <fieldset hidden={!!preview} disabled={busy || !!preview}>
      <div className="sim-grid">
        <label>投资账户<select name="account_id" required defaultValue={accounts.length===1 ? accounts[0].id : ""}>
          <option value="" disabled>选择账户</option>
          {accounts.map(a=><option key={a.id} value={a.id}>{a.alias} · {a.broker}</option>)}
        </select></label>
        <label>共享风险（%）<input defaultValue={rate} readOnly={!!rate} name="risk_pct" type="number" min="0.0001" step="0.0001" max="100" required/></label>
        <label>每手股数<input name="lot" type="number" min="1" step="1" defaultValue="1" required/></label>
        <label>每股往返费用（美元）<input {...price} min="0" name="cost" defaultValue="0"/></label>
      </div>
      <label>本批股数<input name="planned_quantity" type="number" min="1" step="1" required={!!rate}
        placeholder={rate ? "按整手分配" : "留空按可用额度计算"}/></label>
      <h4>多头价格区间（美元）</h4>
      <p>按入场上限计算整手股数。止损低于支撑，入场下限不得低于支撑，上限须低于阻力。</p>
      <div className="sim-grid sim-levels">
        {levels.map(([name,label])=><label key={name}>{label}<input {...price} name={name}/></label>)}
      </div>
      <label>逻辑失效条件<textarea name="invalidation" rows={2} required maxLength={600}/></label>
    </fieldset>
    {preview && <div aria-live="polite">
      <Summary snap={preview} accounts={accounts}/>
      <p className="sim-note">请核对美元金额。各批共用批准额度。分批保存会升级账本至版本 10，建议先备份。</p>
    </div>}
    {error && <p role="alert">{error}</p>}
    <div className="ev-actions">
      <button disabled={busy} className="primary-button">{preview ? "确认保存模拟计划" : "预览模拟计划"}</button>
      {preview && <button type="button" disabled={busy} onClick={()=>setPreview(null)}>返回修改</button>}
    </div>
  </form>;
}

function Quote({plan,refresh}:{plan:Plan;refresh:()=>void}) {
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const [time,setTime] = useState("");
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = new FormData(e.currentTarget);
    setBusy(true); setError("");
    try {
      await postLocal(root+"/"+plan.id+"/check",{
        price:fields.get("price"), source:fields.get("source"), observed_at:time+"+08:00",
      });
      refresh();
    } catch (err) { setError(failure(err)); }
    finally { setBusy(false); }
  }
  return <form onSubmit={submit}>
    <h4>手工检查报价</h4>
    <p>使用建单后、当日最近 15 分钟内的报价。仅检查本次输入，无自动监控。</p>
    <div className="sim-grid sim-quote">
      <label>报价（美元）<input {...price} name="price"/></label>
      <label>报价来源<input name="source" required maxLength={600}/></label>
      <label>观测时间（新加坡）<input type="datetime-local" step="1" value={time.slice(0,19)} required onChange={e=>setTime(e.target.value)}/></label>
      <button type="button" disabled={busy} onClick={()=>setTime(new Date(Date.now()+8*3600000).toISOString().slice(0,23))}>填入当前时间</button>
    </div>
    {error && <p role="alert">{error}</p>}
    <button disabled={busy} className="primary-button">检查并记录</button>
  </form>;
}

function Panel(props:Props) {
  const [count,reload] = useState(0);
  const refresh = ()=>reload(n=>n+1);
  const history = useApiResource<Plan[]>("/api/v1/"+root+"?decision_id="+props.decisionId,count);
  const wealth = useApiResource<Pick<Book,"accounts"|"plan">>("/api/v1/accounts/wealth?version="+props.wealthVersion,count);
  if (history.loading || wealth.loading) return <LoadingBlock rows={1}/>;
  if (!history.data || !wealth.data) return <ErrorBlock message={history.error ?? wealth.error ?? "读取失败"} onRetry={refresh}/>;
  const plan = history.data[0];
  const {accounts,plan:allocation} = wealth.data;
  if (!plan) return props.active ? <Draft {...props} accounts={accounts.filter(a=>allocation?.scope[a.id]==="invest")} refresh={refresh}/>
    : <p>此决策未建立模拟计划。</p>;
  return <>
    {props.active && <details className="sim-add">
      <summary>追加模拟计划</summary>
      <p>共用原批准额度。撤单释放未成交部分，减仓不恢复额度。</p>
      <Draft {...props} accounts={accounts.filter(a=>allocation?.scope[a.id]==="invest")}
        rate={plan.snapshot.terms.risk_pct} refresh={refresh}/>
    </details>}
    {history.data.map(row=><article key={row.id}>
      <SavedPlan plan={row} accounts={accounts} active={props.active} refresh={refresh}/>
    </article>)}
  </>;
}

function SavedPlan({plan,accounts,active,refresh}:{plan:Plan;accounts:Account[];active:boolean;refresh:()=>void}) {
  const latest = plan.checks[0]?.snapshot;
  return <>
    <p>模拟计划 #{plan.id} · {stamp(plan.recorded_at)} 新加坡时间 · 金额单位为美元</p>
    <Summary snap={plan.snapshot} accounts={accounts}/>
    {latest && <p className="sim-note" role={latest.status==="blocked" ? "alert" : "status"}>
      最近检查{statusText[latest.status]} · {latest.observation.price} 美元 · {latest.reason}
    </p>}
    {plan.order_ref ? <p role="status">已登记委托 {plan.order_ref}，请在机会池上方「模拟订单与成交」核对。</p>
      : active && latest?.status==="alert" && <OpenOrder planId={plan.id} refresh={refresh}/>}
    {active && !plan.order_ref ? <Quote plan={plan} refresh={refresh}/> : !active && <p>该批准已失效或被替代，只可查看记录。</p>}
    <h4>检查历史（{plan.checks.length}）<small>新加坡时间</small></h4>
    {plan.checks.map(({snapshot:s,recorded_at})=><div className="sim-row" key={recorded_at}>
      <strong>{s.observation.price} 美元</strong>
      <span>{statusText[s.status]} · {s.reason}</span>
      <small>{s.observation.source} · 观测 {stamp(s.observation.observed_at)} · 检查 {stamp(recorded_at)}</small>
    </div>)}
  </>;
}

export default function SimulationPlan(props:Props) {
  const [open,toggle] = useState(false);
  return <section className="sim-plan">
    <div className="ev-heading">
      <span>决策 #{props.decisionId} · 仅模拟，不提交订单</span>
      <button aria-expanded={open} onClick={()=>toggle(!open)}>{open ? "收起模拟计划" : props.active ? "手工模拟计划" : "查看模拟记录"}</button>
    </div>
    {open && <Panel {...props}/>}
  </section>;
}
