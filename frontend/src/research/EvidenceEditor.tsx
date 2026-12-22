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
export const phases={consensus:"发布前共识",initial:"初值",revision:"修订值",reaction:"市场反应"};
export const sectors=["AI","设备","DRAM","NAND","HDD"];
export const companySections={thesis:"商业模式与竞争优势",forecast:"盈利共识",earnings:"财报与每股收益",filing:"SEC 文件",guidance:"管理层指引",valuation:"估值快照"};
export type Section=keyof typeof companySections;
export type Phase=keyof typeof phases;
export type Observation={event_key:string;edition:number} & (
  {kind:"macro";release_at:string;phase:Phase} |
  {kind:"company";section:Section;basis:"GAAP"|"adjusted"|null;value:string|null} |
  {kind:"industry";sector:string;driver:string;direction:string}
);
export type Claim = {
  observation?:Observation|null;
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
    {item.observation && <p>{item.observation.event_key} · 第 {item.observation.edition} 期 · {item.observation.kind==="macro"?
      phases[item.observation.phase]+" · 首发 "+stamp(item.observation.release_at):
      item.observation.kind==="company"?companySections[item.observation.section]+(item.observation.value?
        " · "+item.observation.value+(item.observation.section==="valuation"?" 倍":" 美元/股")+" · "+(item.observation.basis==="GAAP"?"GAAP":"调整后"):""):
      [item.observation.sector,item.observation.driver,item.observation.direction].join(" · ")}</p>}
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
type Props = {companySection?:Section;period?:string;mode?:Phase|"industry";assets:Assets;day:string;asset:string;category:Category;prior?:Revision;
  done:(asset:string,version:number,eventKey?:string)=>void;cancel:()=>void};
export default function EvidenceEditor({assets,day,asset,category,prior,done,cancel,mode,companySection,period}:Props) {
  const obs=prior?.observation;
  const company=obs?.kind==="company"?obs.section:companySection;
  const metric=company==="forecast"||company==="earnings"||company==="valuation";
  const coverage=obs?.kind==="macro"?obs.phase:obs?.kind==="industry"?"industry":mode;
  const industry=coverage==="industry";
  const choices=Object.fromEntries(Object.entries(assets).filter(([key])=>key.startsWith("macro:")===Boolean(coverage&&!industry)));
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
        if(company) {
          fields.observation={kind:"company",section:company,event_key:values.event_key,edition:Number(values.edition),
            basis:values.basis??null,value:values.value??null};
          fields.category=kind;
          for(const key of ["event_key","edition","basis","value"]) delete fields[key];
        }
        if(coverage) {
          const common={event_key:values.event_key,edition:Number(values.edition)};
          fields.observation=industry?{...common,kind:"industry",sector:values.sector,driver:values.driver,direction:values.direction}:
            {...common,kind:"macro",phase:coverage,release_at:values.release_at+"+08:00"};
          fields.category=kind;
          for(const key of ["event_key","edition","sector","driver","direction","release_at"]) delete fields[key];
        }
        for(const k of keys(times)) fields[k]=values[k]+"+08:00";
        move(await postLocal<Preview>(root+"/preview",{item:fields,id:prior?.id,previous:prior?.version}));
      } else if(preview) {
        const saved=await postLocal<{version:number}>(root+"/confirm",{token:preview.token});
        done(preview.item.asset_id,saved.version,preview.item.observation?.event_key);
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
            <option value="" disabled>请选择</option>{options(choices)}</select></label>
          <label>证据分类<select name="category" disabled={!!coverage||!!company} value={kind} onChange={e=>choose(e.target.value as Category)}>
            {keys(categories).map(k=><option value={k} key={k}>{categories[k][0]}</option>)}</select></label>
        </div>
        {company && <>
          <h4>{companySections[company]}</h4>
          <p>同一财期使用相同标识。财报请注明营收、利润率、自由现金流和资本回报，SEC 文件请在来源填写链接或编号。</p>
          <div className="ev-fields">
            <label>财期<input required name="event_key" maxLength={100} readOnly={!!obs} defaultValue={obs?.event_key??period} placeholder="例如 2025 Q4"/></label>
            <label>本财期发布批次<input name="edition" type="number" min="1" max="100000" required readOnly={!!obs} defaultValue={obs?.edition??1}/></label>
            {metric&&<>
              <label>每股收益口径<select name="basis" defaultValue={obs?.kind==="company"?obs.basis??"GAAP":"GAAP"}>
                <option value="GAAP">GAAP</option><option value="adjusted">调整后</option>
              </select></label>
              <label>{company==="valuation"?"滚动市盈率（倍）":"每股收益（美元）"}
                <input required name="value" type="text" inputMode="decimal" defaultValue={obs?.kind==="company"?obs.value??"":""}/>
              </label>
            </>}
          </div>
        </>}
        {coverage && <>
          <h4>{industry?"行业变化":phases[coverage]}</h4>
          <p>{industry?"填写可核实的变化和比较区间。":"同一事件的各阶段请使用相同标识和首发时间。事件时间填写本次观测时间。"} 更正已存内容请使用修订，新的发布批次请递增期次。</p>
          <div className="ev-fields">
            <label>事件标识<input name="event_key" required maxLength={100} readOnly={!!obs} defaultValue={obs?.event_key} placeholder={industry?"例如 2026 Q1 存储月报":"例如 2026-01 CPI 同比"}/></label>
            <label>本阶段期次<input type="number" name="edition" required min="1" max="100000" readOnly={!!obs||coverage==="initial"} defaultValue={obs?.edition??1}/></label>
            {industry?<>
              <label>产业<select name="sector" defaultValue={obs?.kind==="industry"?obs.sector:undefined}>
                {sectors.map(k=><option key={k}>{k}</option>)}</select></label>
              <label>证据维度<select name="driver" defaultValue={obs?.kind==="industry"?obs.driver:undefined}>
                {["供需","库存","价格","资本开支","技术"].map(k=><option key={k}>{k}</option>)}</select></label>
              <label>指标方向<select name="direction" defaultValue={obs?.kind==="industry"?obs.direction:"待核实"}>
                {["上升","持平","下降","分化","待核实"].map(k=><option key={k}>{k}</option>)}</select></label>
            </>:<label>首次发布时间 · 新加坡<input name="release_at" type="datetime-local" step="1" required defaultValue={obs?.kind==="macro"?local(obs.release_at):""}/></label>}
          </div>
        </>}
        <label>{categories[kind][1]}<textarea name="statement" rows={3} required maxLength={4000} defaultValue={prior?.statement}/></label>
        <label>来源或判断依据<input name="source" readOnly={!!obs} required maxLength={500} defaultValue={prior?.source}/></label>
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
