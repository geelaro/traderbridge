import {FormEvent,useEffect,useState} from "react";
import {postLocal,useApiResource} from "../api";
import {LoadingBlock,ErrorBlock} from "../components/Shared";
import "./evidence.css";
import "./company.css";
import "./studies.css";

type Item=Record<string,string|string[]|number|null>;
type RecordRow={id:string;version:number;recorded_at:string;reason:string|null;item:Item};
type WindowRow={days:number;end?:string;issue?:string;stock_pct?:string;benchmark_pct?:string;gap_pp?:string;
  marks?:({close:string;source:string}|null)[]};
type EventRow=RecordRow & {baseline?:WindowRow & {kind:string;start?:string};start:string|null;tradable:string|null;overlap:boolean;history:RecordRow[];windows:WindowRow[]};
type Profile=RecordRow & {events:EventRow[];summary:{days:number;valid:number;total:number;low:string|null;high:string|null}[]};
type Board={profiles:Profile[];baselines:Record<string,string>;symbols:string[];cutoff:string;engine:string|null;can_edit:boolean};
type Props={targetDate:string;refreshKey:number;onRetry:()=>void};
type Draft={kind:"strategy"|"event";prior?:RecordRow};
type Preview={token:string;item:Item;version:number;reason:string|null};
const families:Record<string,string>={trend:"跨资产绝对趋势",relative:"个股相对强弱",surprise:"重大事件预期差"};
const allocationHorizons:Record<string,string>={short:"短期主动仓",medium:"中期主动仓",core:"长期核心仓"};
const outcomes:Record<string,string>={pending:"待验证",success:"成功",failure:"失败",untraded:"未交易",abandoned:"放弃"};
const rules={hypothesis:"研究假设",mechanism:"收益来源与风险",horizon:"投资期限",entry:"入场规则",exit:"退出规则",sample:"样本口径",costs:"费用口径",regime:"适用状态",invalidation:"失效条件"};
const facts={event_key:"原始事件编号",category:"事件类别",published_at:"首次公开时间",acquired_at:"取得资料时间",consensus:"当时共识",initial:"首发初值",source:"资料来源",evidence:"原始证据"};
const labels:Record<string,string>={name:"策略名称",family:"研究类型",universe:"标的池",benchmark:"基准",allocation_horizon:"仓位期限分类",...rules,symbol:"标的",...facts,revision:"修订值",outcome:"样本状态"};
const when=(s:string|null)=>s?s.slice(0,19).replace("T"," "):"未覆盖";
const keyOf=(p:RecordRow)=>p.id+"-"+p.version;
const num=(v:string|undefined)=>v==null?"—":String(Number(v));

function Fields({item}:{item:Item}){
  return <dl>{Object.entries(labels).map(([k,label])=>{
    const v=item[k];
    if(v==null)return null;
    const text=k==="family"?families[String(v)]:k==="allocation_horizon"?allocationHorizons[String(v)]:k==="outcome"?outcomes[String(v)]:k.endsWith("_at")?when(String(v)):Array.isArray(v)?v.join("、"):v;
    return <div key={k}><dt>{label}</dt><dd>{text}</dd></div>;
  })}</dl>;
}

function Editor({draft,board,profile,close}:{draft:Draft;board:Board;profile?:Profile;close:(saved?:RecordRow)=>void}){
  const {kind,prior}=draft;
  const item=prior?.item;
  const [family,choose]=useState(String(item?.family??"trend"));
  const [preview,show]=useState<Preview|null>(null);
  const [busy,wait]=useState(false);
  const [error,fail]=useState("");
  const isEvent=kind==="event";
  const value=(k:string)=>String(item?.[k]??"");
  useEffect(()=>{document.querySelector<HTMLElement>(".studies h3")?.focus()},[preview]);
  async function send(e:FormEvent<HTMLFormElement>){
    e.preventDefault();
    wait(true);fail("");
    try{
      if(preview){
        const saved=await postLocal<RecordRow>("research/studies/confirm",{token:preview.token});
        close(saved);return;
      }
      const f=new FormData(e.currentTarget);
      const read=(k:string)=>String(f.get(k)??"").trim();
      if(!isEvent&&!f.getAll("universe").length){fail("请至少勾选一个研究标的");return}
      const payload:Item={kind};
      if(isEvent && profile){
        Object.assign(payload,{strategy:profile.id,strategy_version:profile.version,symbol:read("symbol"),outcome:read("outcome"),revision:read("revision")||null});
        for(const k of Object.keys(facts)){
          payload[k]=k.endsWith("_at")?(prior?value(k):read(k)+"+08:00"):read(k);
        }
      }else{
        Object.assign(payload,{name:read("name"),family,universe:f.getAll("universe"),benchmark:read("benchmark"),allocation_horizon:read("allocation_horizon")||null});
        for(const k of Object.keys(rules))payload[k]=read(k);
      }
      show(await postLocal<Preview>("research/studies/preview",{item:payload,...(prior?{id:prior.id,previous:prior.version,reason:read("reason")}:{})}));
    }catch(err){fail(err instanceof Error?err.message:String(err));show(null)}
    finally{wait(false)}
  }
  return <form className="ev-editor ev-detail" onSubmit={send}>
    <h3 tabIndex={-1}>{preview?"核对":prior?"修订":"新增"}{isEvent?"事件 · "+profile?.item.name+" V"+profile?.version:"策略档案"}{preview?" · V"+preview.version:""}</h3>
    <fieldset disabled={busy}>
      <div hidden={!!preview}>
        {!isEvent?<><div className="ev-fields">
          <label>策略名称<input required name="name" maxLength={100} readOnly={!!prior} defaultValue={value("name")}/></label>
          <label>研究类型<select value={family} onChange={e=>choose(e.target.value)}>{Object.entries(families).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
          <label>对照基准<select name="benchmark" defaultValue={value("benchmark")||"SPY"}>{["SPY","QQQ","VGT","SMH"].map(s=><option key={s}>{s}</option>)}</select></label>
          <label>仓位期限分类<select name="allocation_horizon" defaultValue={value("allocation_horizon")}><option value="">未分类</option>{Object.entries(allocationHorizons).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
        </div>
        <p className="study-note">参考基线 · {board.baselines[family]}</p>
        <fieldset><legend>标的池 · 勾选研究对象，排除所选基准</legend><div className="study-pool">{board.symbols.map(s=>
          <label key={s}><input type="checkbox" name="universe" value={s} defaultChecked={(item?.universe as string[]|undefined)?.includes(s)}/>{s}</label>)}</div></fieldset>
        <div className="ev-fields">{Object.entries(rules).map(([k,l])=>
          <label key={k}>{l}<textarea required name={k} maxLength={k==="horizon"?100:800} rows={2} defaultValue={value(k)}/></label>)}</div>
        </>:<>
        <p>时间按新加坡时间（UTC+8）填写。转载沿用原始事件编号，修订时保留首次信息。</p>
        <div className="ev-fields">
          <label>标的<select name="symbol" defaultValue={value("symbol")}>{(profile?.item.universe as string[]).filter(s=>!prior||s===value("symbol")).map(s=><option key={s}>{s}</option>)}</select></label>
          <label>样本状态<select name="outcome" defaultValue={value("outcome")||"pending"}>{Object.entries(outcomes).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
          {Object.entries(facts).map(([k,l])=><label key={k}>{l}
            {k==="evidence"?<textarea rows={3} required name={k} maxLength={800} defaultValue={value(k)}/>:
            <input type={k.endsWith("_at")?"datetime-local":"text"} step={k.endsWith("_at")?1:undefined}
              name={k} required maxLength={["event_key","category"].includes(k)?100:800} readOnly={!!prior&&k!=="source"}
              defaultValue={k.endsWith("_at")?value(k).slice(0,19):value(k)}/>}</label>)}
          {prior&&<label>修订值<input name="revision" maxLength={800} defaultValue={value("revision")}/></label>}
        </div></>}
        {prior&&<label>修订原因<input required name="reason" maxLength={800}/></label>}
      </div>
      {preview&&<><Fields item={preview.item}/>{preview.reason&&<p>修订原因 · {preview.reason}</p>}</>}
      {error&&<p role="alert">{error}</p>}
      <div className="ev-actions"><button className="primary-button">{preview?"确认保存":"预览"}</button>
        <button type="button" onClick={()=>preview?show(null):close()}>{preview?"返回修改":"取消"}</button></div>
    </fieldset>
  </form>;
}

function EventDetail({row,edit}:{row:EventRow;edit?:()=>void}){
  const b=row.baseline;
  return <details className="ev-detail">
    <summary>{row.item.symbol} · {row.item.event_key} · {row.item.category} · {outcomes[String(row.item.outcome)]} · V{row.version}
      {row.overlap&&<b>　窗口重叠</b>}</summary>
    <p>首次可交易 {when(row.tradable)} · 起算收盘 {row.start??"未覆盖"} · 记录于 {when(row.recorded_at)}</p>
    {b?<p className="study-note">首发前 {b.days} 日{b.kind==="trend"?"绝对收益":"相对收益"} · {b.issue??(b.kind==="trend"?num(b.stock_pct)+"%":num(b.gap_pp)+" 个百分点")}
      {b.end&&" · "+b.start+" 至 "+b.end}</p>:
      <p className="study-note">首发初值 {row.item.initial} · 当时共识 {row.item.consensus}</p>}
    <table><thead><tr>{["窗口与结果日","标的 %","基准 %","超额百分点"].map(v=><th key={v}>{v}</th>)}</tr></thead>
      <tbody>{row.windows.map(w=><tr key={w.days}><th scope="row">{w.days} 日<small>{w.end??"—"}</small></th>
        {w.issue?<td colSpan={3}>{w.issue}</td>:<><td>{num(w.stock_pct)}</td><td>{num(w.benchmark_pct)}</td><td>{num(w.gap_pp)}</td></>}</tr>)}</tbody>
    </table>
    <Fields item={row.item}/>
    {row.reason&&<p>修订原因 · {row.reason}</p>}
    <details><summary>收盘价及来源</summary><p>依次为标的起止价、基准起止价。绝对趋势只使用标的。</p>
      {b&&<p>首发前 · {b.marks?.map(m=>m?num(m.close)+"（"+m.source+"）":"缺价").join(" / ")??b.issue}</p>}
      {row.windows.map(w=><p key={w.days}>{w.days} 日 · {w.marks?.map(m=>m?num(m.close)+"（"+m.source+"）":"缺价").join(" / ")??w.issue}</p>)}</details>
    {row.history.map(r=><details key={r.version}><summary>V{r.version} · {when(r.recorded_at)} · {r.reason??"原始记录"}</summary><Fields item={r.item}/></details>)}
    {edit&&<button onClick={edit}>修订事件</button>}
  </details>;
}

function Page({targetDate,refreshKey,onRetry}:Props){
  const [minute,at]=useState("");
  const [selected,pick]=useState("");
  const [draft,open]=useState<Draft|null>(null);
  const [refresh,reload]=useState(0);
  const [status,filter]=useState("");
  const [notice,notify]=useState("");
  const url="/api/v1/research/studies?"+new URLSearchParams({day:targetDate,...(minute?{minute}:{})});
  const {data,error,loading}=useApiResource<Board>(url,refreshKey+refresh);
  if(loading)return <LoadingBlock rows={5}/>;
  if(error||!data)return <ErrorBlock message={error??"档案暂不可用"} onRetry={onRetry}/>;
  const profiles=data.profiles;
  const profile=profiles.find(r=>keyOf(r)===selected)??profiles[0];
  const editable=data.can_edit&&profile&&!profiles.some(r=>r.id===profile.id&&r.version>profile.version);
  const rows=profile?.events.filter(r=>!status||r.item.outcome===status);
  function close(saved?:RecordRow){
    if(saved){
      if(draft?.kind==="strategy")pick(keyOf(saved));
      else if(profile)pick(keyOf(profile));
      notify((draft?.kind==="event"?"事件":"策略")+"已保存 V"+saved.version);filter("");reload(r=>r+1);
    }
    open(null);
  }
  if(draft&&data.can_edit)return <section className="evidence studies"><Editor draft={draft} profile={profile} board={data} close={close}/></section>;
  return <section className="evidence company studies">
    <div className="ev-heading"><h2>策略档案与事件研究</h2>{data.can_edit&&<button className="primary-button" onClick={()=>open({kind:"strategy"})}>新增策略</button>}</div>
    <div className="ev-tools">
      {!!profiles.length&&<label>研究档案<select value={keyOf(profile)} onChange={e=>{pick(e.target.value);filter("");notify("")}}>
        {profiles.map(p=><option key={keyOf(p)} value={keyOf(p)}>{p.item.name} · V{p.version}</option>)}</select></label>}
      <label>回放至（UTC+8）<input type="time" value={minute} onChange={e=>{at(e.target.value);notify("")}}/></label>
      {minute&&<button onClick={()=>at("")}>清除时间</button>}
      <small>截至 {when(data.cutoff)} · {data.can_edit?"可编辑":"只读"}</small>
    </div>
    {notice&&<p role="status">{notice}</p>}
    {!profile?<><p className="ev-empty">当前时点暂无策略档案。先定义策略和对照基准，再登记事件。</p>
      <h3>三类研究基线</h3>{Object.values(data.baselines).map(b=><p key={b} className="study-note">{b}</p>)}</>:<>
      <div className="ev-heading"><h3>{profile.item.name} · V{profile.version}</h3>
        {editable&&<button onClick={()=>open({kind:"strategy",prior:profile})}>修订策略</button>}</div>
      <p>{families[String(profile.item.family)]} · 对照 {profile.item.benchmark} · {profile.item.horizon} · {when(profile.recorded_at)}</p>
      <p className="study-note">{profile.item.hypothesis}</p>
      <details className="ev-detail"><summary>查看策略规则及证伪条件</summary>
        <p>参考基线 · {data.baselines[String(profile.item.family)]}</p>
        <Fields item={profile.item}/>{profile.reason&&<p>修订原因 · {profile.reason}</p>}</details>
      <h3>事件窗口 · {profile.events.length} 条记录</h3>
      <p>按获取后首个美股常规收盘价起算，使用同日标的与基准的价格收益，未扣交易费用。历史回放使用本机现有日线。</p>
      <div className="study-grid">{profile.summary.map(s=><div key={s.days}>
        <small>{s.days} 日 · 覆盖 {s.valid}/{s.total}</small>
        <strong>{s.valid?(s.low===s.high?num(s.low!):num(s.low!)+" 至 "+num(s.high!)):"—"}</strong>
      </div>)}</div>
      <p>全部记录的超额区间（百分点）。同一标的 60 日窗口重叠时请勿视作独立样本。事件后表现无法证明因果关系。</p>
      {!data.engine&&<p role="alert">原生计算扩展不可用，暂停计算收益。</p>}
      <div className="ev-tools"><label>样本状态<select value={status} onChange={e=>filter(e.target.value)}>
        <option value="">全部</option>{Object.entries(outcomes).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
        {editable&&<button className="primary-button" onClick={()=>open({kind:"event"})}>登记事件</button>}</div>
      {!rows.length&&<p className="ev-empty">当前筛选下暂无事件。</p>}
      {rows.map(r=><EventDetail key={keyOf(r)} row={r} edit={data.can_edit?()=>open({kind:"event",prior:r}):undefined}/>)}
    </>}
  </section>;
}
export default function Studies(props:Props){return <Page key={props.targetDate} {...props}/>;}
