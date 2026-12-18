import { useState } from "react";
import { postLocal, useApiResource } from "../api";

export const categories = {
  fact: ["客观事实","原始资料能直接验证什么？"],
  consensus: ["市场共识","谁在何时给出了什么一致预期？"],
  inference: ["研究推论","证据支持怎样的推断？"],
  judgment: ["主观判断","你个人如何权衡这些信息？"],
};
const grades = {high:"高",medium:"中",low:"低",unverified:"待核实"};
const states = {current:"当前",delayed:"延迟",historical:"历史",missing:"缺失"};
const notes = {bull:"多头逻辑",bear:"空头逻辑与最强反证",bias:"潜在偏差",assumption:"关键假设",invalidation:"可观察的失效条件"};
const times = {event_at:"事件时间",published_at:"发布时间",acquired_at:"获取时间"};
type Ref = {day:string;slot:string;version:number};
export type Category = keyof typeof categories;
export type Claim = {
  category:Category;asset_id:string;statement:string;source:string;status:keyof typeof states;
  reliability:keyof typeof grades;rationale:string;review_day:string|null;reason:string;briefing:Ref|null;
} & Record<keyof typeof notes | keyof typeof times,string>;
export type Revision = Claim & {id:string;version:number;recorded_at:string};
export type Assets = Record<string,string>;
export const root = "research/evidence";
const local = (iso:string)=>new Date(Date.parse(iso)+28800000).toISOString().slice(0,19);
export const stamp = (iso:string)=>local(iso).replace("T"," ");
const keys = <T extends object>(values:T)=>Object.keys(values) as (keyof T & string)[];
const options = (values:Record<string,string>)=>Object.entries(values).map(([k,v])=><option key={k} value={k}>{v}</option>);
const refKey = (ref:Ref)=>ref.slot+" V"+ref.version;

function Citation({reference:r}:{reference:Ref}) {
  const [show,setShow]=useState(false);
  const [retry,bump]=useState(0);
  const {data,error,loading}=useApiResource<{content:string;source:string}>(show?
    "/api/v1/research/briefings/edition?"+new URLSearchParams({day:r.day,slot:r.slot,version:String(r.version)}):null,retry);
  return <details onToggle={e=>setShow(e.currentTarget.open)}>
    <summary>引用简报 · {r.day} {refKey(r)}</summary>
    {loading && <p>读取中…</p>}
    {error && <button onClick={()=>bump(n=>n+1)}>重新读取原文</button>}
    {data && <><p>{data.source}</p><pre>{data.content}</pre></>}
  </details>;
}

export function EvidenceDetail({item,assets}:{item:Claim;assets:Assets}) {
  return <div className="ev-detail">
    <h3>{assets[item.asset_id]} · {categories[item.category][0]}</h3>
    <pre>{item.statement}</pre>
    <p>来源 · {item.source}</p>
    <p>数据状态 · {states[item.status]}　可靠性 · {grades[item.reliability]}　{item.rationale}</p>
    {keys(times).map(k=><small key={k}>{times[k]} · {stamp(item[k])}</small>)}
    {item.briefing && <Citation reference={item.briefing}/>}
    <h4>分析备注</h4>
    <dl>{keys(notes).map(k=><div key={k}><dt>{notes[k]}</dt><dd>{item[k]||"未记录"}</dd></div>)}</dl>
    <p>下一验证日期 · {item.review_day||"待定"}</p>
    {item.reason && <p>修订原因 · {item.reason}</p>}
  </div>;
}

type Preview = {token:string;version:number;item:Claim};
type Props = {assets:Assets;day:string;asset:string;category:Category;prior?:Revision;
  done:(asset:string,version:number)=>void;cancel:()=>void};
export default function EvidenceEditor({assets,day,asset,category,prior,done,cancel}:Props) {
  const [kind,choose]=useState(category);
  const [link,attach]=useState(!!prior?.briefing);
  const [refDay,date]=useState(prior?.briefing?.day??day);
  const [preview,review]=useState<Preview|null>(null);
  const [error,fail]=useState("");
  const [busy,wait]=useState(false);
  const briefs=useApiResource<{day:string;rows:(Ref & {source:string})[]}>(link&&refDay?
    "/api/v1/research/briefings?day="+refDay:null,0);
  const refs=briefs.data?.day===refDay?briefs.data.rows:[];
  function move(next:Preview|null) {
    review(next);fail("");
    requestAnimationFrame(()=>document.querySelector<HTMLElement>(".ev-editor h3")?.focus());
  }
  async function submit(form?:FormData) {
    wait(true);fail("");
    try {
      if(form) {
        const values=Object.fromEntries(form);
        const item={...values,asset_id:prior?.asset_id||values.asset_id,review_day:values.review_day||null,
          briefing:link?refs.find(r=>refKey(r)===values.reference):null};
        if(link&&!item.briefing) throw Error("请选择已归档的简报版本");
        const r=item.briefing;
        const body={...item,briefing:r?{day:r.day,slot:r.slot,version:r.version}:null};
        const fields:Record<string,unknown>={...body};
        delete fields.reference;
        for(const k of keys(times)) fields[k]=values[k]+"+08:00";
        move(await postLocal<Preview>(root+"/preview",{item:fields,id:prior?.id,previous:prior?.version}));
      } else if(preview) {
        const saved=await postLocal<{version:number}>(root+"/confirm",{token:preview.token});
        done(preview.item.asset_id,saved.version);
      }
    } catch(e) {fail(e instanceof Error?e.message:"保存失败")}
    finally {wait(false)}
  }
  return <section className="ev-editor">
    <h3 tabIndex={-1}>{preview?"确认研究证据 V"+preview.version:prior?"修订证据 V"+prior.version:"新增研究证据"}</h3>
    <form hidden={!!preview} onSubmit={e=>{e.preventDefault();submit(new FormData(e.currentTarget))}}>
      <fieldset disabled={busy}>
        <div className="ev-fields">
          <label>研究对象<select name="asset_id" required disabled={!!prior} defaultValue={prior?.asset_id||asset}>
            <option value="" disabled>请选择</option>{options(assets)}</select></label>
          <label>证据分类<select name="category" value={kind} onChange={e=>choose(e.target.value as Category)}>
            {keys(categories).map(k=><option value={k} key={k}>{categories[k][0]}</option>)}</select></label>
        </div>
        <label>{categories[kind][1]}<textarea name="statement" rows={3} required maxLength={4000} defaultValue={prior?.statement}/></label>
        <label>来源或判断依据<input name="source" required maxLength={500} defaultValue={prior?.source}/></label>
        <div className="ev-fields">{keys(times).map(k=><label key={k}>{times[k]} · 新加坡
          <input name={k} type="datetime-local" step="1" required defaultValue={prior?local(prior[k]):""}/></label>)}</div>
        <div className="ev-fields">
          <label>数据状态<select name="status" required defaultValue={prior?.status??""}><option value="" disabled>请选择</option>{options(states)}</select></label>
          <label>可靠性<select name="reliability" defaultValue={prior?.reliability??"unverified"}>{options(grades)}</select></label>
          <label>可靠性依据<input name="rationale" required maxLength={1000} defaultValue={prior?.rationale}/></label>
        </div>
        <label><input type="checkbox" checked={link} onChange={e=>attach(e.target.checked)}/> 关联已有简报版本</label>
        {link && <div className="ev-fields">
          <label>简报日期<input type="date" required max={day} value={refDay} onChange={e=>date(e.target.value)}/></label>
          <label>时段与版本<select name="reference" required key={refDay+refs.length}
            defaultValue={prior?.briefing?.day===refDay?refKey(prior.briefing):""}>
            <option disabled value="">{briefs.loading?"读取中":briefs.error?"读取失败":refs.length?"请选择":"当日无归档"}</option>
            {refs.map(r=><option key={refKey(r)} value={refKey(r)}>{refKey(r)} · {r.source}</option>)}</select></label>
        </div>}
        <h4>分析备注 · 与证据正文分别保存</h4>
        <div className="ev-fields">{keys(notes).map(k=><label key={k}>{notes[k]}
          <textarea name={k} rows={2} maxLength={2000} defaultValue={prior?.[k]}/></label>)}
          <label>下一验证日期<input name="review_day" type="date" defaultValue={prior?.review_day??""}/></label></div>
        {prior && <label>修订原因<input name="reason" required maxLength={500}/></label>}
        <div className="ev-actions"><button className="primary-button">预览证据</button><button type="button" onClick={cancel}>取消</button></div>
      </fieldset>
    </form>
    {preview && <><EvidenceDetail assets={assets} item={preview.item}/>
      <div className="ev-actions"><button className="primary-button" disabled={busy} onClick={()=>submit()}>确认保存</button>
        <button disabled={busy} onClick={()=>move(null)}>返回修改</button></div></>}
    {busy && <p role="status">正在处理…</p>}{error && <p role="alert">{error}</p>}
  </section>;
}
