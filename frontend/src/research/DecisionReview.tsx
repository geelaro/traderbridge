import SimulationPlan from "./SimulationPlan";
import ContinuousReview from "./ContinuousReview";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { postLocal, useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import "./decisionReview.css";

const root = "accounts/decisions";
const statuses:Record<string,string> = {
  watch:"观察", pending:"待确认", defer:"暂缓", reject:"否决", invalid:"失效", approved:"人工批准",
};
const results:Record<string,string> = {missing:"待补证", fail:"未通过", pass:"通过"};
const prompts:Record<string,string> = {
  logic:"价值来源、催化剂和最强反方观点", edge:"市场已计入什么？如何验证预期差？",
  evidence:"来源是否可靠？有无冲突或遗漏？", reward:"上下行空间与安全边际是否可接受？",
  budget:"可用现金、风险限额与集中度", exit:"入场、退出、复核时间和证伪条件",
};
type Ref = {id:string;version:number;statement:string;source:string;asset_id:string;review_day:string|null};
type Plan = {id:number;amount:string;loss:string;base:string};
type Action = {status:string;reason:string;expires:string;gates:Record<string,{result:string;note:string}>};
type Snapshot = {
  opportunity:{version:number;item:{thesis:string}}; evidence:Ref[]; action:Action; issues:string[];
  reservation:Plan|null; budget_version:number; wealth_version:number; actor:string;
};
type Board = {
  today:string; opportunity:{version:number;item:{due:string}}; gates:Record<string,string>;
  evidence:Ref[]; reservations:Plan[]; issues:string[]; effective:string; invalid_reasons:string[];
  history:{id:number;recorded_at:string;version:number;snapshot:Snapshot}[];
};
type Props = {asset:string;horizon:string;version:number;onRetry:()=>void;onSaved:()=>void};

function planLabel(p:Plan) {
  return "#"+p.id+" · 投入 "+p.amount+" "+p.base+" · 风险 "+p.loss+" "+p.base;
}

function RecordView({snap,gates}:{snap:Snapshot;gates:Board["gates"]}) {
  return <div className="decision-record">
    <strong>{statuses[snap.action.status]} · {snap.action.reason}</strong>
    <p>判断人 {snap.actor==="owner" ? "所有者" : snap.actor} · 有效至 {snap.action.expires} · 机会 V{snap.opportunity.version} · 估值 V{snap.wealth_version} · 预算 V{snap.budget_version}</p>
    <p>{snap.opportunity.item.thesis}</p>
    {snap.reservation && <p>在途预算 {planLabel(snap.reservation)}</p>}
    {Object.entries(snap.action.gates).map(([k,g])=><div key={k} className="decision-line">
      <b>{gates[k]}</b><span>{results[g.result]}</span><span>{g.note}</span>
    </div>)}
    {snap.evidence.map(ref=><p key={ref.id}>{ref.source} · V{ref.version} · {ref.statement}</p>)}
    {!!snap.issues.length && <p className="decision-warning">批准受限 · {snap.issues.join("，")}</p>}
  </div>;
}

function ReviewForm({asset,horizon,version,data,done}:Props & {data:Board;done:()=>void}) {
  const [preview,show] = useState<(Snapshot & {token:string})|null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [approve,check] = useState(false);
  const last = data.history[0];
  const formRef = useRef<HTMLFormElement>(null);
  useEffect(()=>{
    if (!error) formRef.current?.scrollIntoView({block:"start"});
  },[preview,error]);
  const approving = preview?.action.status==="approved";
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const get = (key:string)=>String(form.get(key) ?? "").trim();
    setBusy(true); setError("");
    try {
      if (preview) {
        await postLocal(root+"/confirm",{token:preview.token,approve});
        done();
        return;
      }
      const gates = Object.fromEntries(Object.keys(data.gates).map(k=>[k,{result:get(k),note:get(k+"Note")}]));
      const refs = data.evidence.filter(r=>form.has(r.id)).map(r=>[r.id,r.version]);
      show(await postLocal<Snapshot & {token:string}>(root+"/preview",{
        asset_id:asset,horizon,opportunity_version:version,previous:last?.version ?? 0,
        evidence:Object.fromEntries(refs),gates,reason:get("reason"),status:get("status"),
        reservation:Number(get("plan")) || null,expires:get("expires"),
      }));
    } catch (err) {
      show(null); check(false);
      setError(err instanceof Error ? err.message : "请重新核对");
    } finally {setBusy(false);}
  }
  return <form className="decision-form" ref={formRef} onSubmit={submit}>
    <fieldset hidden={!!preview} disabled={busy || !!preview}>
      <h4>关联研究证据</h4>
      <p>至少选择一条本标的证据，可同时引用其他标的。<a href="/research/evidence">查看研究证据</a></p>
      {data.evidence.map(ref=><label key={ref.id} className="decision-ref">
        <input name={ref.id} type="checkbox"/>
        <span>{ref.asset_id===asset ? "本标的" : ref.asset_id} · {ref.source} · V{ref.version} · {ref.statement}
          {ref.review_day && <small> · 复核日 {ref.review_day}</small>}</span>
      </label>)}
      <h4>在途预算</h4>
      <p>沿用已登记的占用，审批不会新增或释放资金。<a href="/wealth">核对财富与预算</a></p>
      <label>预算编号<select name="plan"><option value="">暂未关联</option>
        {data.reservations.map(p=><option key={p.id} value={p.id}>{planLabel(p)}</option>)}
      </select></label>
      {!!data.issues.length && <p className="decision-warning">{data.issues.join("，")}</p>}
      <h4>逐关判断</h4>
      <p>批准需要今日报价和估值。跨日、证据修订或预算变化后需重新审核。</p>
      {Object.entries(data.gates).map(([key,label],i)=><div key={key} className="decision-gate">
        <label>{i+1} · {label}<select name={key}>
          {Object.entries(results).map(([value,text])=><option key={value} value={value}>{text}</option>)}
        </select></label>
        <label>{prompts[key]}<input name={key+"Note"} required maxLength={600} aria-label={label+"理由"}/></label>
      </div>)}
      <div className="ev-fields">
        <label>决策状态<select name="status">
          {Object.entries(statuses).map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>有效至（新加坡时间）<input name="expires" type="date" required defaultValue={data.today}/></label>
      </div>
      <label>决定与变更原因<textarea name="reason" required maxLength={600}/></label>
    </fieldset>
    {preview && <>
      <h4>核对决策 · V{(last?.version ?? 0)+1}</h4>
      <RecordView snap={preview} gates={data.gates}/>
      {approving && !preview.issues.length && <label className="decision-ref">
        <input type="checkbox" checked={approve} onChange={e=>check(e.target.checked)}/>
        本人已核对六关与在途预算，确认批准此版本
      </label>}
    </>}
    {error && <p role="alert">{error}</p>}
    <div className="ev-actions">
      <button className="primary-button" disabled={busy || (approving && (!approve || !!preview?.issues.length))}>
        {preview ? approving ? "确认批准" : "确认记录" : "预览决策"}
      </button>
      {preview && <button type="button" disabled={busy} onClick={()=>{show(null);check(false);}}>返回修改</button>}
    </div>
  </form>;
}

export default function DecisionReview(props:Props) {
  const [count,reload] = useState(0);
  const [editing,edit] = useState(false);
  const query = new URLSearchParams({asset_id:props.asset,horizon:props.horizon});
  const {data,loading,error} = useApiResource<Board>("/api/v1/"+root+"?"+query,count);
  if (loading) return <LoadingBlock rows={1}/>;
  if (!data || data.opportunity.version!==props.version)
    return <ErrorBlock message={error ?? "机会已更新，请刷新后重试"} onRetry={props.onRetry}/>;
  return <section className="decision-review">
    <div className="ev-heading">
      <strong>六关决策 · {statuses[data.effective]}</strong>
      <button onClick={()=>edit(!editing)}>{editing ? "取消" : "评估六关"}</button>
    </div>
    {!!count && <p role="status">已保存决策 #{data.history[0]?.id} · V{data.history[0]?.version}</p>}
    {!!data.invalid_reasons.length && <p className="decision-warning">{data.invalid_reasons.join("，")}</p>}
    {editing && <ReviewForm {...props} data={data} done={()=>{edit(false);reload(n=>n+1);props.onSaved();}}/>}
    {data.effective==="approved" && !editing && <ContinuousReview key={"continuous:"+data.history[0].id}
      asset={props.asset} horizon={props.horizon} decisionId={data.history[0].id}/>}
    {data.effective==="approved" && !editing && <SimulationPlan key={data.history[0].id} active decisionId={data.history[0].id}
      asset={props.asset} horizon={props.horizon} wealthVersion={data.history[0].snapshot.wealth_version}/>}
    {data.history.map(r=><details key={r.id}>
      <summary>决策 #{r.id} · V{r.version} · {statuses[r.snapshot.action.status]} · {r.recorded_at.slice(0,16).replace("T"," ")}</summary>
      <RecordView snap={r.snapshot} gates={data.gates}/>
      {r.snapshot.action.status==="approved" && (data.effective!=="approved" || r.id!==data.history[0].id) &&
        <SimulationPlan active={false} decisionId={r.id} asset={props.asset} horizon={props.horizon} wealthVersion={r.snapshot.wealth_version}/>}
    </details>)}
  </section>;
}
