import {useEffect,useState} from "react";
import {useApiResource} from "../api";
import {ErrorBlock,LoadingBlock} from "../components/Shared";
import EvidenceEditor,{EvidenceDetail,phases,sectors,stamp,type Assets,type Revision,type Phase} from "./EvidenceEditor";
import "./evidence.css";
import "./coverage.css";

type Release={event_key:string;asset_id:string;release_at:string} & Record<Phase,Revision[]>;
type Board={assets:Assets;cutoff:string;can_edit:boolean;calendar:Release[];sectors:Record<string,Revision[]>};
type Props={targetDate:string;refreshKey:number;onRetry:()=>void};
const stages=Object.keys(phases) as Phase[];

function PriorVersions({record,day,minute,assets}:{record:Revision;day:string;minute:string;assets:Assets}) {
  const [show,toggle]=useState(false);
  const [retry,bump]=useState(0);
  const params=new URLSearchParams({day,record_id:record.id,...(minute?{minute}:{})});
  const {data,loading,error}=useApiResource<{rows:Revision[]}>(show?"/api/v1/research/evidence?"+params:null,retry);
  return <details onToggle={e=>toggle(e.currentTarget.open)}>
    <summary>查看更正前的证据</summary>
    {loading&&<p>正在读取历史版本…</p>}
    {error&&<button onClick={()=>bump(n=>n+1)}>重试读取历史版本</button>}
    {data?.rows.filter(r=>r.version<record.version).map(r=><div key={r.version}>
      <h4>V{r.version} · {stamp(r.recorded_at)}</h4>
      <EvidenceDetail item={r} assets={assets}/>
    </div>)}
  </details>;
}

function Report({targetDate,refreshKey,onRetry}:Props) {
  const [minute,at]=useState("");
  const [sector,pick]=useState("");
  const [mode,select]=useState<Phase|"industry">("consensus");
  const [edit,open]=useState<Revision|"new"|null>(null);
  const [count,reload]=useState(0);
  const [notice,notify]=useState("");
  const url="/api/v1/research/coverage?"+new URLSearchParams({day:targetDate,...(minute?{minute}:{})});
  const {data,error,loading}=useApiResource<Board>(url,refreshKey+count);
  useEffect(()=>{
    if(edit) document.querySelector<HTMLElement>(".ev-editor h3")?.focus();
  },[edit]);
  if(loading) return <LoadingBlock rows={5}/>;
  if(error||!data) return <ErrorBlock message={error??"无法读取研究记录"} onRetry={onRetry}/>;
  const {assets,calendar,can_edit}=data;
  const prior=edit&&edit!=="new"?edit:undefined;
  if(edit && can_edit) return <section className="evidence">
    <EvidenceEditor mode={mode} prior={prior} assets={assets} day={targetDate} asset=""
      category={prior?.category??(mode==="consensus"?"consensus":"fact")}
      cancel={()=>open(null)} done={(_,v)=>{open(null);pick("");notify("已保存证据 V"+v);reload(n=>n+1);}}/>
  </section>;
  function detail(r:Revision) {
    const o=r.observation;
    return <details key={r.id}>
      <summary>
        {o?.kind==="industry" && <b>{assets[r.asset_id]} · {o.driver} {o.direction}　</b>}
        {r.statement}
        <small>{r.source} · {stamp(r.published_at)} · V{r.version}</small>
        {(r.reliability==="unverified"||r.status==="missing"||r.status==="delayed")&&<small>数据或来源待核对</small>}
        {o?.kind==="macro"&&o.phase==="consensus"&&r.recorded_at>=o.release_at&&<small>首发后补录</small>}
      </summary>
      <EvidenceDetail item={r} assets={assets}/>
      <p>保存于 {stamp(r.recorded_at)} · {r.id}</p>
      {r.version>1&&<PriorVersions record={r} day={targetDate} minute={minute} assets={assets}/>}
      {can_edit&&<button onClick={()=>open(r)}>修订此条</button>}
    </details>;
  }
  return <section className="evidence coverage">
    <div className="ev-heading"><h2>宏观与行业</h2><a href={"/research/evidence?date="+targetDate}>研究证据与历史版本</a></div>
    <div className="ev-tools">
      <label>回放至该分钟末<input type="time" value={minute} onChange={e=>{at(e.target.value);notify("");}}/></label>
      {minute&&<button onClick={()=>at("")}>清除时点</button>}
      {can_edit&&<>
        <label>新增类型<select value={mode} onChange={e=>select(e.target.value as typeof mode)}>
          {stages.map(k=><option key={k} value={k}>{phases[k]}</option>)}
          <option value="industry">行业变化</option>
        </select></label>
        <button className="primary-button" onClick={()=>{notify("");open("new");}}>新增证据</button>
      </>}
      <small>新加坡时间 · 截至 {stamp(data.cutoff)}</small>
    </div>
    {notice&&<p role="status">{notice}</p>}
    <h3>宏观发布日历</h3>
    <p>按首次发布时间排列。展开记录可核对原文、获取时间及关联简报。</p>
    {!calendar.length&&<p className="ev-empty">该时点尚无已保存的宏观发布记录。</p>}
    {calendar.map(event=><article key={JSON.stringify([event.asset_id,event.event_key,event.release_at])}>
      <h4>{assets[event.asset_id]} · {event.event_key}　<small>{stamp(event.release_at)}</small></h4>
      <div className="release-stages">{stages.map(k=><div key={k}>
        <b>{phases[k]}</b>{event[k].length?event[k].map(detail):<p>暂无记录</p>}
      </div>)}</div>
    </article>)}
    <div className="ev-heading sector-heading"><h3>行业变化</h3>
      <select aria-label="筛选产业" value={sector} onChange={e=>pick(e.target.value)}>
        <option value="">全部产业</option>{sectors.map(k=><option key={k}>{k}</option>)}
      </select>
    </div>
    {sectors.filter(k=>!sector||k===sector).map(k=><div className="sector-line" key={k}>
      <b>{k==="设备"?"半导体设备":k}</b>
      <div>{data.sectors[k].length?data.sectors[k].map(detail):<p>暂无可追溯证据</p>}</div>
    </div>)}
  </section>;
}
export default function Coverage(props:Props) {
  return <Report key={props.targetDate} {...props}/>;
}
