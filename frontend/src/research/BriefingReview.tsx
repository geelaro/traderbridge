import { useEffect, useRef, useState } from "react";
import { postLocal, useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import "./briefingReview.css";

type Ref = {day:string;slot:string;version:number};
const status = {covered:"已核对",uncovered:"未覆盖",failed:"获取失败"};
const outcomes = {morning:"晨报检查",missing_baseline:"比较基线缺失",changed:"有实质变化",
  unchanged:"无实质变化",uncovered:"未覆盖",failed:"获取失败"};
type Outcome = keyof typeof outcomes;
type Checks = Record<string,{status:keyof typeof status;note:string}>;
type Assessment = {checks:Checks;reason:string;outcome:Outcome;changes:Record<string,string>};
type Saved = {revision:number;assessment:Assessment;saved_at:string};
type Report = {previous:number;selected:Saved|null;baseline:number|null;morning_revision:number;morning_check:Saved|null;
  checks:string[];fields:string[];draft:Checks;delta:null|{state:"different"|"same"|"missing_baseline";added:string[];removed:string[]}};
type Preview = {token:string;revision:number;assessment:Assessment;morning_check:Saved|null};
type Props = {edition:Ref;writable:boolean;refreshKey:number};
const path="research/briefings/review";
const dateTime=(s:string)=>new Date(s).toLocaleString("zh-CN",{timeZone:"Asia/Singapore",hour12:false});

function Difference({report:r}:{report:Report}) {
  const d=r.delta;
  if(!d) return null;
  if(!r.baseline) return <p>没有可用的晨报原文，不计算增量。可单独核对午间七项。</p>;
  return <div className="delta-text">
    <p>固定基线 · 晨报 V{r.baseline}　{d.state==="same"?"原文行无变化":"原文有差异，需确认是否有实质变化"}</p>
    {d.state==="different" && <div>{([["午间新增",d.added],["午间未再提及",d.removed]] as const).map(([title,lines])=>
      <details key={title}><summary>{title} · {lines.length} 行</summary>
        <pre>{lines.join("\n")||"无"}</pre></details>)}</div>}
    <small>按行比对，忽略空行、首尾空白和调序。未再提及的内容不自动判为失效。</small>
  </div>;
}

function checkChange(am:Checks[string],pm:Checks[string]) {
  if(am.status!==pm.status) return "覆盖状态变化";
  if(am.status!=="covered") return "两次均缺数据";
  return am.note===pm.note?"内容相同":"内容有变化";
}

function Results({data,preview}:{data:Report;preview:Preview|null}) {
  const assessment=preview?.assessment??data.selected?.assessment;
  const base=preview?preview.morning_check:data.morning_check;
  const rows=assessment?.checks??data.draft;
  return <>
    {assessment && <div className="delta-result">
      <b>{outcomes[assessment.outcome]}</b><p>{assessment.reason}</p>
      {assessment.outcome==="changed" && <dl>{data.fields.map(k=>
        <div key={k}><dt>{k}</dt><dd>{assessment.changes[k]||"未记录"}</dd></div>)}</dl>}
    </div>}
    <h4>SPCX 七项检查 · {assessment?(preview?"待确认":"已保存"):"待人工核对"}</h4>
    {!assessment && <p>仅读取形如「SPCX 趋势：原文」的独立行。未识别项请对照原文补充。</p>}
    {data.baseline && <p>{base?"对照晨报检查 R"+base.revision:"此时无晨报检查记录，仍可对照原文"}</p>}
    <div className="delta-list">
      {data.checks.map(k=>{
        const row=rows[k],am=base?.assessment.checks[k];
        return <div key={k}><b>{k}</b>
          {am && assessment && <small className="delta-change">{checkChange(am,row)}</small>}
          {am && <div><small>08:00 · {status[am.status]}</small><p>{am.note||"—"}</p></div>}
          <div><small className={"delta-"+row.status}>{data.delta?"14:00":"08:00"} · {assessment?status[row.status]:row.status==="covered"?"原文摘录":row.status==="failed"?"原文标记获取失败":"未识别"}</small>
            <p>{row.note||"—"}</p></div>
        </div>;
      })}
    </div>
  </>;
}

function Panel({edition,writable,data,done}:{edition:Ref;writable:boolean;data:Report;done:()=>void}) {
  const prior=data.selected?.assessment;
  const forced=!data.delta?"morning":!data.baseline?"missing_baseline":null;
  const [result,choose]=useState<Outcome|"">(forced??prior?.outcome??"");
  const [editing,edit]=useState(false);
  const [preview,review]=useState<Preview|null>(null);
  const [busy,wait]=useState(false);
  const [error,fail]=useState("");
  const title=useRef<HTMLHeadingElement>(null);
  const rows=prior?.checks??data.draft;
  function move() {requestAnimationFrame(()=>title.current?.focus())}
  async function save(form?:FormData) {
    wait(true);fail("");
    try {
      if(form) {
        const get=(name:string)=>String(form.get(name)??"").trim();
        const checks=Object.fromEntries(data.checks.map(k=>[k,{status:get("state"+k),note:get("note"+k)}]));
        const changes=result==="changed"?Object.fromEntries(data.fields.map(k=>[k,get(k)])):{};
        const assessment={outcome:result,changes,checks,reason:get("reason")};
        const body={edition:{day:edition.day,slot:edition.slot,version:edition.version},
          previous:data.previous,morning_revision:data.morning_revision,assessment};
        review(await postLocal<Preview>(path+"/preview",body));move();
      } else if(preview) {
        await postLocal(path+"/confirm",{token:preview.token});done();
      }
    } catch(e) {fail(e instanceof Error?e.message:"核对失败")}
    finally {wait(false)}
  }
  return <>
    <h3 tabIndex={-1} ref={title}>{preview?"核对预览 R"+preview.revision:editing?"填写核对记录":data.delta?"晨午增量分析":"晨报专项检查"}</h3>
    <Difference report={data}/>
    {data.selected && !editing && <small>核对 R{data.selected.revision} · 保存于 {dateTime(data.selected.saved_at)}（新加坡）</small>}
    {(!editing||preview) && <Results data={data} preview={preview}/>}
    {!editing && writable && <button className="primary-button" onClick={()=>{edit(true);move()}}>{prior?"修订核对记录":"开始核对"}</button>}
    {editing && <form hidden={!!preview} onSubmit={e=>{e.preventDefault();save(new FormData(e.currentTarget))}}>
      <fieldset disabled={busy}>
        {forced?<p>{outcomes[forced]}</p>:<label>午间结论<select required name="outcome" value={result} onChange={e=>choose(e.target.value as Outcome)}>
          <option disabled value="">请选择</option>
          {data.delta?.state==="different" && <option value="changed">有实质变化</option>}
          <option value="unchanged">无实质变化</option><option value="uncovered">未覆盖</option><option value="failed">获取失败</option>
        </select></label>}
        {result==="changed" && <div className="brief-fields">{data.fields.map(k=>
          <label key={k}>{k}<textarea rows={2} name={k} maxLength={2000} defaultValue={prior?.changes[k]}/></label>)}</div>}
        <label>核对依据或缺失原因<textarea required rows={2} name="reason" maxLength={2000} defaultValue={prior?.reason}/></label>
        <h4>SPCX 七项检查</h4>
        {data.baseline && <p>本次保存将关联{data.morning_revision?"晨报检查 R"+data.morning_revision:"晨报原文，不含检查记录"}。预览时可核对。</p>}
        <p>逐项确认原文、数据缺口或失败原因。只有明确标注 SPCX 的行会预填。</p>
        {data.checks.map(k=><div className="delta-field" key={k}>
          <label>{k}<select name={"state"+k} defaultValue={rows[k].status}>
            {Object.entries(status).map(([v,s])=><option key={v} value={v}>{s}</option>)}</select></label>
          <label>依据或原因<textarea name={"note"+k} rows={2} maxLength={2000} defaultValue={rows[k].note}/></label>
        </div>)}
        <div className="brief-actions"><button className="primary-button">预览核对</button>
          <button type="button" onClick={()=>{edit(false);fail("");choose(forced??prior?.outcome??"");move()}}>取消</button></div>
      </fieldset>
    </form>}
    {preview && <div className="brief-actions"><button className="primary-button" disabled={busy} onClick={()=>save()}>确认保存</button>
      <button disabled={busy} onClick={()=>{review(null);fail("");move()}}>返回修改</button></div>}
    {error && <p role="alert">{error}</p>}
  </>;
}

export default function BriefingReview({edition,writable,refreshKey}:Props) {
  const [revision,pick]=useState(0);
  const [refresh,bump]=useState(0);
  const [saved,notify]=useState(false);
  const query=new URLSearchParams({day:edition.day,slot:edition.slot,version:String(edition.version),
    ...(revision?{revision:String(revision)}:{})});
  const {data,error,loading}=useApiResource<Report>("/api/v1/"+path+"?"+query,refreshKey+refresh);
  const root=useRef<HTMLElement>(null);
  useEffect(()=>{if(saved)root.current?.focus()},[saved,refresh]);
  return <section className="brief-review" tabIndex={-1} ref={root}>
    {saved && <p className="brief-note" role="status">核对已保存</p>}
    {loading?<LoadingBlock rows={3}/>:error?<ErrorBlock message={error} onRetry={()=>bump(n=>n+1)}/>:data && <>
      {!!data.previous && <label className="delta-version">核对版本 <select value={revision} onChange={e=>{notify(false);pick(Number(e.target.value))}}>
        <option value={0}>最新 R{data.previous}</option>
        {Array.from({length:data.previous-1},(_,i)=><option value={data.previous-i-1} key={i}>R{data.previous-i-1}</option>)}
      </select></label>}
      <Panel key={revision} data={data} edition={edition} writable={writable&&!revision}
        done={()=>{notify(true);bump(n=>n+1)}}/>
      <p>核对记录仅用于研究，不自动创建投资机会或交易计划。</p>
    </>}
  </section>;
}
