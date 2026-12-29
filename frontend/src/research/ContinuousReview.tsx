import { useState, type FormEvent } from "react";
import { postLocal, useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import "./continuousReview.css";

const dimensions = {fundamental:"基本面预期差",valuation:"估值与风险收益",trend:"绝对及相对趋势",macro:"宏观与行业"} as const;
type Dimension = keyof typeof dimensions;
type Ref = {id:string;version:number;source:string;statement:string;status:string;reliability:string};
type Options = {decision_id:number; accounts:{id:string;alias:string}[]; evidence:Ref[];
  profiles:{id:string;version:number;item:{name:string;family:string;horizon:string}}[];
  reservation:{amount:string;loss:string}; reviews:{id:number;recorded_at:string;report:Result}[]};
type Result = {token?:string;reason:string;model:string;engine:string;result:{status:string;signal:string;target_pct:string;
  target:string;existing:string;difference:string;constrained:string;threshold:string;cost:string;loss:string;
  quantity:number;limited:boolean}};
type Props = {asset:string;horizon:string;decisionId:number};
const fields = [
  ["maximum","最大许可仓位 %"],["buffer","缓冲宽度 %"],["risk_pct","单笔风险比例 %"],
  ["entry","报价 / 入场价 USD"],["exit_price","止损价 USD"],["cost","每股往返费用 USD"],
  ["slippage","每股滑点 USD"],["frozen","本户额外冻结 USD"],["lot","每手股数"],
] as const;
const statuses:Record<string,string> = {add:"复核增持",reduce_review:"复核减仓",hold:"保持原仓",
  buffer:"缓冲区内",lot:"不足一手",budget:"预算不足",pending:"先核对在途",over_limit:"优先复核超限"};
const nowLocal = () => new Date(Date.now()+8*3600000).toISOString().slice(0,19);
const dims = Object.keys(dimensions) as Dimension[];

function Form({data,...props}:Props & {data:Options}) {
  const [result,show] = useState<Result|null>(null);
  const [error,fail] = useState("");
  const [busy,wait] = useState(false);
  const [saved,record] = useState("");
  const [history,remember] = useState(data.reviews);
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f=new FormData(e.currentTarget);
    const value=(k:string)=>String(f.get(k)??"");
    const profile=data.profiles.find(p=>p.id+":"+p.version===value("strategy"));
    if (!profile || data.decision_id!==props.decisionId) { fail("策略或决策已变化，请刷新"); return; }
    const ratings=Object.fromEntries(dims.map(k=>{
      const ref=data.evidence.find(r=>r.id===value(k));
      return [k,{id:ref?.id,version:ref?.version,score:value(k+"Score"),basis:value(k+"Basis")}];
    }));
    const inputs=Object.fromEntries(fields.map(([k])=>[k,value(k)]));
    wait(true);fail("");show(null);record("");
    try {
      show(await postLocal<Result>("accounts/decisions/continuous",{
        ...inputs, lot:Number(value("lot")), asset_id:props.asset,horizon:props.horizon,decision_id:props.decisionId,
        strategy:profile.id,strategy_version:profile.version,account_id:value("account"),ratings,
        max_age_days:Number(value("age")),observed_at:value("time")+"+08:00",source:value("source"),
        invalidated:f.get("invalidated")==="on",cycle:value("cycle"),invalidation:value("invalidation"),
      }));
    } catch(err) {fail(err instanceof Error?err.message:"试算失败");}
    finally {wait(false);}
  }
  async function confirm() {
    if (!result?.token) return;
    wait(true);fail("");
    try {
      const r=await postLocal<{id:number;duplicate:boolean}>("accounts/decisions/continuous/confirm",{token:result.token});
      record(r.duplicate?"已有相同复核记录":"已保存复核 #"+r.id);
      remember(h=>[{id:r.id,recorded_at:new Date().toISOString(),report:result},...h.filter(x=>x.id!==r.id)]);
    } catch(err) {fail(err instanceof Error?err.message:"保存失败");}
    finally {show(null);wait(false);}
  }
  return <><form onSubmit={submit} onChange={()=>{show(null);fail("");record("");}}>
    <fieldset disabled={busy}>
      <p>已批准预算 {data.reservation.amount} USD · 压力损失上限 {data.reservation.loss} USD。评分权重为 30 / 25 / 25 / 20，属于研究试算。</p>
      <div className="ev-fields">
        <label>策略版本<select required name="strategy" defaultValue=""><option value="" disabled>请选择</option>
          {data.profiles.map(p=><option key={p.id+":"+p.version} value={p.id+":"+p.version}>{p.item.name} · V{p.version} · {p.item.horizon}</option>)}</select></label>
        <label>资金账户<select required name="account" defaultValue=""><option value="" disabled>请选择</option>
          {data.accounts.map(a=><option key={a.id} value={a.id}>{a.alias}</option>)}</select></label>
        <label>证据有效天数<input required name="age" type="number" min="1" max="3650"/></label>
      </div>
      <h4>独立证据评分</h4>
      {dims.map(k=><section key={k} className="continuous-dimension">
        <h4>{dimensions[k]}</h4>
        <div className="ev-fields">
          <label>审批绑定证据<select required name={k} defaultValue=""><option value="" disabled>请选择</option>
            {data.evidence.map(r=><option key={r.id} value={r.id}>{r.source} · V{r.version} · {r.statement.slice(0,40)}</option>)}</select></label>
          <label>强度 0–1<input required name={k+"Score"} type="number" min="0" max="1" step="0.000001"/></label>
          <label>评分依据<input required name={k+"Basis"} maxLength={600}/></label>
        </div>
      </section>)}
      <h4>仓位与执行条件</h4>
      <div className="ev-fields">{fields.map(([k,label])=><label key={k}>{label}
        <input required name={k} type="number" min={k==="lot"?"1":"0"} step={k==="lot"?"1":"0.000001"}
          defaultValue={k==="lot"?"1":undefined}/></label>)}
        <label>报价时间 UTC+8<input required name="time" type="datetime-local" step="1" defaultValue={nowLocal()}/></label>
        <label>报价来源<input required name="source" maxLength={600}/></label>
        <label>复核周期<input required name="cycle" maxLength={600}/></label>
        <label>证伪条件<input required name="invalidation" maxLength={600}/></label>
      </div>
      <label className="continuous-check"><input name="invalidated" type="checkbox"/> 已发现基本面证伪</label>
      <button className="primary-button">{busy?"正在试算…":"试算仓位与缓冲"}</button>
    </fieldset>
    {error && <p role="alert">{error}</p>}
    {result && <div className="continuous-result" aria-live="polite">
      <h4>{statuses[result.result.status]} · {result.result.quantity} 股</h4>
      <p>{result.reason}</p>
      <dl>{([
        ["信号强度",result.result.signal],["目标仓位 %",result.result.target_pct],
        ["目标金额",result.result.target],["当前含在途敞口",result.result.existing],
        ["调整后敞口",result.result.constrained],["目标差额",result.result.difference],
        ["缓冲及成本门槛",result.result.threshold],["预计费用及滑点",result.result.cost],
        ["预计风险变化",result.result.loss],
      ] as const).map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      {result.result.limited && <p>目标调整量已受批准预算或现金限制。</p>}
      <small>{result.model} · pios_core {result.engine} · 金额为 USD。试算不会预留资金。</small>
      <button type="button" disabled={busy} onClick={confirm}>确认保存复核</button>
    </div>}
    {saved && <p role="status">{saved}</p>}
  </form>
  {!!history.length && <details><summary>历史复核 · {history.length} 条</summary>
    {history.map(h=><details key={h.id}><summary>#{h.id} · {h.recorded_at.slice(0,16).replace("T"," ")} · {statuses[h.report.result.status]}</summary>
      <p>{h.report.reason} · 信号 {h.report.result.signal} · 目标 {h.report.result.target_pct}%</p>
      <p>调整后敞口 {h.report.result.constrained} USD · 费用 {h.report.result.cost} USD</p>
    </details>)}
  </details>}</>;
}

export default function ContinuousReview(props:Props) {
  const [open,toggle]=useState(false);
  const [revision,reload]=useState(0);
  const url="/api/v1/accounts/decisions/continuous?"+new URLSearchParams({asset_id:props.asset,horizon:props.horizon});
  const {data,loading,error}=useApiResource<Options>(open?url:null,revision);
  return <section className="continuous-review">
    <button aria-expanded={open} onClick={()=>toggle(!open)}>{open?"收起连续仓位试算":"连续仓位与执行缓冲试算"}</button>
    {open && <><p>沿用当前六关批准及预算。仅供复核，调整需另行人工确认。</p>
      <button onClick={()=>reload(n=>n+1)}>刷新试算依据</button>
      {loading?<LoadingBlock rows={2}/>:error?<ErrorBlock message={error} onRetry={()=>reload(n=>n+1)}/>:
        data && <Form key={revision+":"+data.decision_id} data={data} {...props}/>}</>}
  </section>;
}
