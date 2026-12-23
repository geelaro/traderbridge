import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { postLocal, useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import type { Account } from "../wealth/PlanEditor";

const root = "accounts/sim-orders";
const reasons = {price_stop:"价格止损",invalidation:"基本面证伪",rebalance:"调整仓位"};
const kinds = {reduce:"模拟减仓",open:"模拟委托",fill:"模拟成交",cancel:"取消余单",unmatched:"无计划成交"};
const states = {open:"未成交",partial:"部分成交",filled:"已成交",cancelled:"已取消"};
type Kind = keyof typeof kinds;
type Report = {
  status:keyof typeof states; filled:number; remaining:number; cancelled:number;
  spent:string; reserved:string; released:string; fees:string; outside_band:string[]; over_budget:boolean;
};
type RecordData = {
  symbol:string; report:Report|null;
  execution?:{held:number;elapsed_seconds:number;quantity_gap:number;proceeds:string;sell_fees:string;price_delta:string;fee_delta:string};
  event:{reason?:keyof typeof reasons;kind:Kind;ref:string;account_id:string;quantity?:number;price?:string;fee?:string;executed_at?:string};
};
type Row = {account_id:string;id:number;recorded_at:string;snapshot:RecordData};
type Order = {plan:{id:number;decision_id:number;snapshot:{sizing:{quantity:number}}};events:Row[]};
type Book = {accounts:Account[];symbols:string[];orders:Order[];unmatched:Row[]};
type Preview = RecordData & {token:string;duplicate?:number};
type Done = (message:string)=>void;
const cash = (value:string)=>value.replace(/0+$/,"").replace(/\.$/,"");
const stamp = (value:string)=>new Date(value).toLocaleString("zh-CN",{timeZone:"Asia/Singapore",hour12:false});

function Totals({r,x}:{r:Report;x?:RecordData["execution"]}) {
  return <>
    <p>委托状态 · {states[r.status]}</p>
    <dl className="sim-totals">
      <div><dt>累计买入</dt><dd>{r.filled} 股</dd></div>
      <div><dt>成交支出（含费）</dt><dd>{cash(r.spent)}</dd></div>
      <div><dt>剩余占用 · {r.remaining} 股</dt><dd>{cash(r.reserved)}</dd></div>
      <div><dt>取消释放 · {r.cancelled} 股</dt><dd>{cash(r.released)}</dd></div>
    </dl>
    <p>买入费用 {cash(r.fees)} 美元</p>
    {x && <>
      <strong>模拟持仓 {x.held} 股</strong>
      <p>累计卖出金额 {cash(x.proceeds)} 美元 · 卖出费用 {cash(x.sell_fees)} 美元</p>
      <dl className="sim-totals">
        <div><dt>买入价差总额</dt><dd>{cash(x.price_delta)}</dd></div>
        <div><dt>费用偏差</dt><dd>{cash(x.fee_delta)}</dd></div>
        <div><dt>少买股数</dt><dd>{x.quantity_gap} 股</dd></div>
        <div><dt>委托至本次成交</dt><dd>{x.elapsed_seconds} 秒</dd></div>
      </dl>
      <p>价差按买入上限计算，费用按已买股数的往返预算计算。正值表示超出计划。</p>
    </>}
    {!!r.outside_band.length && <p className="sim-warning">成交价偏离计划区间 · {r.outside_band.join("、")}</p>}
    {r.over_budget && <p className="sim-warning">已成交部分超出对应计划金额，请核对。</p>}
  </>;
}

function Line({data}:{data:RecordData}) {
  const e = data.event;
  return <div className="sim-row">
    <strong>{kinds[e.kind]}</strong>
    <span>{data.symbol} · {e.ref}{e.reason && " · "+reasons[e.reason]}</span>
    {e.executed_at && <small>{stamp(e.executed_at)} · {e.quantity} 股 × {cash(e.price!)} 美元 · 费用 {cash(e.fee!)} 美元</small>}
  </div>;
}

function Entry({kind,planId,book,done,close}:{kind:Kind;planId?:number;book?:Book;done:Done;close:()=>void}) {
  const [preview,setPreview] = useState<Preview|null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [time,setTime] = useState("");
  const form = useRef<HTMLFormElement>(null);
  useEffect(()=>{
    if (preview || error) form.current?.scrollIntoView({block:"start"});
  },[preview,error]);
  const trade = kind==="reduce" || kind==="fill" || kind==="unmatched";
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = new FormData(e.currentTarget);
    setBusy(true);setError("");
    try {
      if (preview) {
        const saved = await postLocal<{id:number;duplicate:boolean}>(root+"/confirm",{token:preview.token});
        done(saved.duplicate ? "回执已存在，未重复登记" : "已记录"+kinds[kind]+" #"+saved.id);
      } else {
        setPreview(await postLocal<Preview>(root+"/preview",{
          kind,plan_id:planId,...Object.fromEntries(fields),
          ...(trade ? {quantity:Number(fields.get("quantity")),executed_at:time+"+08:00"} : {}),
        }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "登记失败，请重新核对");
      setPreview(null);
    } finally {setBusy(false);}
  }
  return <form ref={form} onSubmit={submit} className="sim-entry">
    <h4>{kinds[kind]} · {planId ? "计划 #"+planId : "待核对"}</h4>
    <fieldset disabled={busy || !!preview} hidden={!!preview}>
      <div className="sim-grid">
        {book && <>
          <label>账户<select name="account_id" required defaultValue=""><option value="" disabled>选择账户</option>
            {book.accounts.map(a=><option key={a.id} value={a.id}>{a.alias} · {a.broker}</option>)}</select></label>
          <label>美元标的<select name="symbol" required defaultValue=""><option value="" disabled>选择观察标的</option>
            {book.symbols.map(s=><option key={s}>{s}</option>)}</select></label>
        </>}
        <label>回执编号<input name="ref" maxLength={128} required pattern="[A-Za-z0-9._:\/\-]+" title="限英文字母、数字和 . _ : / - " placeholder="账户内唯一"/></label>
        {kind==="reduce" && <label>减仓原因<select required defaultValue="" name="reason">
          <option value="" disabled>选择原因</option>
          {Object.entries(reasons).map(([value,label])=><option key={value} value={value}>{label}</option>)}
        </select></label>}
        {trade && <>
          <label>成交股数<input name="quantity" type="number" min="1" required/></label>
          <label>成交价（美元）<input name="price" type="number" min="0.000001" step="0.000001" required/></label>
          <label>本笔费用（美元）<input name="fee" type="number" min="0" step="0.000001" required defaultValue="0"/></label>
          <label className="sim-date">成交时间（新加坡）<input type="datetime-local" step="1" required
            value={time.slice(0,19)} onChange={e=>setTime(e.target.value)}/></label>
          <button type="button" onClick={()=>setTime(new Date(Date.now()+8*3600000).toISOString().slice(0,23))}>填入当前时间</button>
        </>}
      </div>
    </fieldset>
    {preview && <div aria-live="polite">
      {book && <p>账户 · {book.accounts.find(a=>a.id===preview.event.account_id)?.alias}</p>}
      <Line data={preview}/>
      {preview.event.reason==="invalidation" && <p className="sim-warning">确认后，同一预算下的计划将停止新入场。请重新研究并申请新预算。</p>}
      {preview.duplicate ? <p>回执 #{preview.duplicate} 已存在，不会重复登记。</p>
        : preview.report ? <Totals r={preview.report} x={preview.execution}/> : <p>仅留存待核对记录，不补建计划。</p>}
      <p>仅记录模拟数据，金额为美元。首次减仓会升级账本至版本 10，建议先备份。</p>
    </div>}
    {error && <p role="alert">{error}</p>}
    <div className="ev-actions">
      <button disabled={busy} className="primary-button">{preview ? "确认" : "预览"}{kinds[kind]}</button>
      {preview && <button type="button" disabled={busy} onClick={()=>setPreview(null)}>返回修改</button>}
      <button type="button" disabled={busy} onClick={close}>放弃录入</button>
    </div>
  </form>;
}

export function OpenOrder({planId,refresh}:{planId:number;refresh:()=>void}) {
  const [editing,edit] = useState(false);
  return editing ? <Entry kind="open" planId={planId} close={()=>edit(false)} done={()=>{
    window.dispatchEvent(new Event("sim-order-saved")); refresh();
  }}/> : <button onClick={()=>edit(true)}>按计划股数登记模拟委托</button>;
}

function OrderRow({order,alias,done}:{order:Order;alias:string;done:Done}) {
  const [kind,edit] = useState<"fill"|"cancel"|"reduce"|null>(null);
  const first = order.events[0].snapshot;
  const last = order.events[order.events.length-1].snapshot;
  const r = last.report!;
  return <article>
    <h3>{first.symbol} · {alias} · {first.event.ref}</h3>
    <p>决策 #{order.plan.decision_id} · 计划 #{order.plan.id} · 委托买入 {order.plan.snapshot.sizing.quantity} 股</p>
    <Totals r={r} x={last.execution}/>
    {!r.remaining && (last.execution?.held ?? r.filled)>0 && (kind==="reduce"
      ? <Entry planId={order.plan.id} kind="reduce" close={()=>edit(null)} done={done}/>
      : <button onClick={()=>edit("reduce")}>登记模拟减仓</button>)}
    {r.remaining>0 && (kind ? <Entry planId={order.plan.id} kind={kind} close={()=>edit(null)} done={done}/>
      : <div className="ev-actions"><button onClick={()=>edit("fill")}>登记模拟成交</button>
        <button onClick={()=>edit("cancel")}>取消剩余委托</button></div>)}
    <details><summary>回执明细（{order.events.length}）</summary>
      {order.events.map(row=><div key={row.id}>
        <Line data={row.snapshot}/><small>登记于 {stamp(row.recorded_at)}</small>
      </div>)}
    </details>
  </article>;
}

export function Ledger({refreshKey = 0, children}: {refreshKey?: number; children?: ReactNode}) {
  const [count,reload] = useState(0);
  const [editing,edit] = useState(false);
  const [message,notify] = useState("");
  const refresh = ()=>reload(n=>n+1);
  useEffect(()=>{
    window.addEventListener("sim-order-saved",refresh);
    return ()=>window.removeEventListener("sim-order-saved",refresh);
  },[]);
  const {data,loading,error} = useApiResource<Book>("/api/v1/"+root,count + refreshKey);
  if (loading) return <LoadingBlock rows={1}/>;
  if (!data) return <ErrorBlock message={error ?? "模拟记录读取失败"} onRetry={refresh}/>;
  const done = (msg:string)=>{edit(false); notify(msg); refresh();};
  const alias = (id:string)=>data.accounts.find(a=>a.id===id)?.alias ?? id;
  return <>
    {children}
    <p>全部期限 · 美元 · 新加坡时间。仅模拟，不影响实账和在途预算。</p>
    {message && <p role="status">{message}</p>}
    {!data.accounts.length || !data.symbols.length ? <p>请先登记账户，并在观察列表添加美元标的。</p> : editing ? <Entry kind="unmatched" book={data} done={done} close={()=>edit(false)}/>
      : <div className="ev-actions"><button onClick={()=>{notify("");edit(true);}}>登记无计划成交</button></div>}
    {data.unmatched.length>0 && <section><h4>待核对（{data.unmatched.length}）</h4>
      {data.unmatched.map(row=><div key={row.id}><Line data={row.snapshot}/><small>{alias(row.account_id)}</small></div>)}
    </section>}
    {!data.orders.length && <p>暂无模拟委托。请在手工模拟计划中检查报价，进入计划区间后登记。</p>}
    {data.orders.map(o=><OrderRow key={o.plan.id} order={o} alias={alias(o.events[0].snapshot.event.account_id)} done={done}/>)}
  </>;
}

export default function SimulationOrders() {
  const [open,toggle] = useState(false);
  return <section className="sim-plan sim-orders">
    <button aria-expanded={open} onClick={()=>toggle(!open)}>{open ? "收起模拟订单" : "模拟订单与成交"}</button>
    {open && <Ledger/>}
  </section>;
}
