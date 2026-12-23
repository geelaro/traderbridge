import { useEffect, useRef, useState } from "react";
import { Plus } from "lucide-react";
import { useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import EvidenceEditor, { categories, EvidenceDetail, root, stamp } from "./EvidenceEditor";
import type { Assets, Category, Revision } from "./EvidenceEditor";
import "./evidence.css";

type Props = {targetDate:string;refreshKey:number;onRetry:()=>void};
type Board = {assets:Assets;cutoff:string;rows:Revision[];can_edit:boolean};
type Draft = {category:Category;prior?:Revision};

const labels = {missing:"资料缺失", delayed:"资料延迟", low:"可信度低", unverified:"待核实"};
type Issue = {kind:keyof typeof labels; first_version:number; recorded_at:string};
type Alerts = {notices:{id:string; version:number; issues:Issue[]}[]};

function QualityAlerts({cutoff,assets,rows,inspect}:Pick<Board,"cutoff"|"assets"|"rows"> & {
  inspect:(id:string,version:number)=>void;
}) {
  const [today,setToday]=useState(false);
  const [retry,reload]=useState(0);
  const url="/api/v1/"+root+"/alerts?"+new URLSearchParams({as_of:cutoff});
  const {data,error,loading}=useApiResource<Alerts>(url,retry);
  if(loading) return <LoadingBlock rows={2}/>;
  if(error) return <ErrorBlock message={error} onRetry={()=>reload(n=>n+1)}/>;
  if(!data) return null;
  const byId=new Map(rows.map(row=>[row.id,row]));
  const entries=data.notices.flatMap(item=>{
    const row=byId.get(item.id);
    if(!row || item.version!==row.version) return [];
    // Both timestamps are returned in Singapore time, including the midnight boundary.
    const issues=item.issues.filter(issue=>!today || issue.recorded_at.slice(0,10)===cutoff.slice(0,10));
    return issues.length?[{row,issues}]:[];
  });
  return <section className="ev-alerts" aria-label="证据质量提醒">
    <div className="ev-column-title">
      <h3>存在问题的证据 <small aria-live="polite">{entries.length} 条</small></h3>
      <label><input type="checkbox" checked={today} onChange={e=>setToday(e.target.checked)}/> 仅看当日新增</label>
    </div>
    {!entries.length && <p>{today?"当日没有新增且仍未解决的问题。":"当前范围没有未解决的问题。"}</p>}
    {entries.map(({row,issues})=><div className="ev-alert-row" key={row.id}>
      <div><b>{assets[row.asset_id]} · V{row.version}</b><p>{row.statement}</p></div>
      <div>{issues.map(issue=><button key={issue.kind} onClick={()=>inspect(row.id,issue.first_version)}>
        {labels[issue.kind]} · {stamp(issue.recorded_at)} 起 · 查看 V{issue.first_version}
      </button>)}</div>
    </div>)}
  </section>;
}

function BoardView({targetDate,refreshKey,onRetry,minute,setMinute,asset,filter}:Props & {
  minute:string;setMinute:(s:string)=>void;asset:string;filter:(s:string)=>void;
}) {
  const [alerts,showAlerts]=useState(false);
  const [draft,edit]=useState<Draft|null>(null);
  const [record,open]=useState("");
  const [version,pick]=useState(0);
  const [notice,notify]=useState("");
  const [refresh,reload]=useState(0);
  const heading=useRef<HTMLHeadingElement>(null);
  const url="/api/v1/"+root+"?"+new URLSearchParams({day:targetDate,...(minute?{minute}:{}),...(record?{record_id:record}:{})});
  const {data,error,loading}=useApiResource<Board>(url,refresh+refreshKey);
  useEffect(()=>{
    if(!data) return;
    if(asset && !Object.hasOwn(data.assets, asset)) filter("");
    const focus=draft?document.querySelector<HTMLElement>(".ev-editor h3"):heading.current;
    focus?.focus({preventScroll:true});
    if(draft || record || notice) window.scrollTo(0,0);
  },[draft,record,data,notice]);
  function close() {edit(null);open("");pick(0)}
  function save(key:string,v:number) {
    close();filter(key);notify("已保存证据 V"+v);reload(n=>n+1);
  }
  const selected=data?.rows.find(r=>r.id===record&&r.version===version)??data?.rows.find(r=>r.id===record);
  const rows=data?.rows.filter(r=>!asset||asset===r.asset_id)??[];
  const locked=!!draft||!!record;
  return <section className="evidence">
    <div className="ev-heading">
      <div><h2 ref={heading} tabIndex={-1}>研究证据</h2>
        <p>仅展示截止时已发布、已获取并已保存的版本。时间按新加坡时区显示。</p></div>
      {locked && <button onClick={close}>返回四栏</button>}
    </div>
    {!locked && <div className="ev-tools">
      <label>研究对象<select value={asset} onChange={e=>{filter(e.target.value);notify("")}}>
        <option value="">全部研究对象</option>
        {Object.entries(data?.assets??{}).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      <label>回放至该分钟末<input type="time" value={minute} onChange={e=>setMinute(e.target.value)}/></label>
      {minute && <button onClick={()=>setMinute("")}>清除时点</button>}
      <button aria-expanded={alerts} onClick={()=>showAlerts(!alerts)}>{alerts?"收起提醒":"质量提醒"}</button>
      {data && <small>{data.can_edit?"当前视图":"只读视图"} · 截至 {stamp(data.cutoff)} · {rows.length} 条</small>}
    </div>}
    {alerts && !locked && data && !loading && !error &&
      <QualityAlerts key={data.cutoff} cutoff={data.cutoff} assets={data.assets} rows={rows}
        inspect={(id,v)=>{notify("");pick(v);open(id)}}/>}
    {notice && <p role="status">{notice}</p>}
    {loading?<LoadingBlock rows={5}/>:error?<ErrorBlock message={error} onRetry={onRetry}/>:!data?null:
      draft?<EvidenceEditor {...draft} day={targetDate} assets={data.assets} asset={asset} cancel={close} done={save}/>:
      record?selected?<article className="ev-history">
        <div className="ev-actions">
          <label>已保存版本<select value={selected.version} onChange={e=>pick(Number(e.target.value))}>
            {data.rows.filter(r=>r.id===record).map(r=><option key={r.version} value={r.version}>V{r.version} · {stamp(r.recorded_at)}</option>)}
          </select></label>
          {data.can_edit && selected.version===data.rows[0]?.version &&
            <button className="primary-button" onClick={()=>edit({category:selected.category,prior:selected})}>修订此条</button>}
        </div>
        <EvidenceDetail item={selected} assets={data.assets}/>
      </article>:<p>此时点暂无可见版本。</p>:
      <div className="ev-columns">{(Object.keys(categories) as Category[]).map(k=>{
        const items=rows.filter(r=>r.category===k);
        return <section key={k} data-category={k}><div className="ev-column-title">
          <h3>{categories[k][0]} <small>{items.length}</small></h3>
          {data.can_edit && <button aria-label={"新增"+categories[k][0]} onClick={()=>{notify("");edit({category:k})}}><Plus size={17}/> 新增</button>}
        </div>
        <p>{categories[k][1]}</p>
        {!items.length && <div className="ev-empty">暂无记录</div>}
        {items.map(r=><button className="ev-card" key={r.id} onClick={()=>{notify("");open(r.id)}}>
          <b>{data.assets[r.asset_id]} · V{r.version}</b><span>{r.statement}</span>
          <small>{r.source}</small><small>发布于 {stamp(r.published_at)}</small>
          <small>可靠性 · {{high:"高",medium:"中",low:"低",unverified:"待核实"}[r.reliability]}　查看详情 →</small>
        </button>)}</section>;
      })}</div>}
  </section>;
}

function Day(props:Props) {
  const [minute,setMinute]=useState("");
  const [asset,filter]=useState(() => new URLSearchParams(window.location.search).get("asset") ?? "");
  return <BoardView key={minute} {...props} minute={minute} setMinute={setMinute} asset={asset} filter={filter}/>;
}

export default function Evidence(props:Props) {
  return <Day key={props.targetDate} {...props}/>;
}
