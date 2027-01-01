import { useEffect, useRef, useState } from "react";
import { FileText, Upload } from "lucide-react";
import { postLocal, useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import "./briefings.css";
import BriefingReview from "./BriefingReview";
import BriefingBody from "./BriefingBody";

const slots = {"08:00":"每日晨报","14:00":"午间更新"};
type Slot = keyof typeof slots;
type Input = {day:string;slot:Slot;source:string;event_at:string;acquired_at:string;content:string};
type Info = Omit<Input,"content"> & {version:number;imported_at:string;digest:string;baseline:number|null};
type Edition = Info & {content:string};
type History = {day:string;can_import:boolean;rows:Info[]};
type Result = {version:number;baseline:number|null;duplicate:boolean};
type Preview = Result & {token:string|null;item:Input;digest:string};
type Props = {targetDate:string;refreshKey:number;onRetry:()=>void};
const api="research/briefings";
const stamp = (s:string)=>new Date(s).toLocaleString("zh-CN",{
  timeZone:"Asia/Singapore",dateStyle:"short",timeStyle:"medium",hour12:false,
});
const message = (e:unknown)=>e instanceof Error ? e.message : "操作未完成，请重试";

function Metadata({item}:{item:Omit<Input,"content">}) {
  return <dl>
    <div><dt>来源</dt><dd>{item.source}</dd></div>
    <div><dt>事件时间</dt><dd>{stamp(item.event_at)}</dd></div>
    <div><dt>获取时间</dt><dd>{stamp(item.acquired_at)}</dd></div>
  </dl>;
}

function ImportForm({day,slot,done,cancel}:{day:string;slot:Slot;done:(r:Result)=>void;cancel:()=>void}) {
  const [source,setSource]=useState("");
  const [event,setEvent]=useState("");
  const [acquired,setAcquired]=useState("");
  const [content,setContent]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [preview,setPreview]=useState<Preview|null>(null);
  const heading=useRef<HTMLHeadingElement>(null);
  useEffect(()=>heading.current?.focus(),[preview]);

  async function load(file:File) {
    setBusy(true);setError("");
    try {
      if(file.size>800000 || !/\.(txt|md|markdown)$/i.test(file.name)) throw Error("请选择不超过 800 KB 的 UTF-8 TXT 或 Markdown 文件");
      const text=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer());
      if(Array.from(text).length>200000 || !text.trim()) throw Error("文件为空或超过 20 万字");
      if(!content || window.confirm("用文件内容替换当前原文？")) setContent(text);
    } catch(e) {setError(e instanceof TypeError?"文件编码无效，请转为 UTF-8":message(e))}
    finally {setBusy(false)}
  }

  async function submit() {
    setBusy(true);setError("");
    try {
      if(preview?.token) {
        done(await postLocal<Result>(api+"/confirm",{token:preview.token}));
      } else {
        const item:Input={day,slot,source,content,event_at:event+"+08:00",acquired_at:acquired+"+08:00"};
        setPreview(await postLocal<Preview>(api+"/preview",item));
      }
    } catch(e) {setError(message(e))}
    finally {setBusy(false)}
  }
  return <section className="brief-editor">
    <h3 ref={heading} tabIndex={-1}>{preview?"核对导入":"导入简报"} · {day} {slot} {slots[slot]}</h3>
    {preview ? <>
      <p className="brief-note" role="status">{preview.duplicate?
        "与 V"+preview.version+" 原文重复，不会新增版本或覆盖原记录。":
        "将保存为 V"+preview.version+"，旧版本仍可查阅。"}</p>
      {slot==="14:00" && <p>{preview.baseline?"晨报基线 V"+preview.baseline:"比较基线缺失 · 没有符合获取时间的同日晨报"}</p>}
      <Metadata item={preview.item}/>
      <BriefingBody content={preview.item.content}/>
      <div className="brief-actions">
        <button className="primary-button" disabled={busy} onClick={()=>preview.duplicate?done(preview):submit()}>
          {preview.duplicate?"查看原版本":"确认导入"}</button>
        <button disabled={busy} onClick={()=>{setPreview(null);setError("")}}>返回修改</button>
        <button disabled={busy} onClick={cancel}>取消</button>
      </div>
    </> : <form onSubmit={e=>{e.preventDefault();submit()}}>
      <fieldset disabled={busy}>
        <div className="brief-fields">
          <label>来源<input name="source" value={source} required maxLength={300} onChange={e=>setSource(e.target.value)} placeholder="来源名称、链接或报告编号"/></label>
          <label>事件时间<input name="event" type="datetime-local" step="1" required value={event} onChange={e=>setEvent(e.target.value)}/></label>
          <label>获取时间<input name="acquired" type="datetime-local" step="1" required value={acquired} onChange={e=>setAcquired(e.target.value)}/></label>
        </div>
        <label>选择已有文件 · UTF-8 文本或 Markdown<input type="file" accept=".md,.txt,.markdown" onChange={e=>{
          const file=e.target.files?.[0];e.target.value="";if(file) load(file);
        }}/></label>
        <label>简报原文 · 最多 20 万字<textarea rows={9} required name="content" value={content}
          onChange={e=>setContent(e.target.value)} placeholder="仅导入有权使用的材料。可直接粘贴原文。"/></label>
        <div className="brief-actions"><button className="primary-button" disabled={!content.trim()||!source.trim()}>预览导入</button>
          <button type="button" onClick={cancel}>取消</button></div>
      </fieldset>
    </form>}
    {busy && <p role="status">正在处理…</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

function Original({row,refreshKey,onRetry}:{row:Info;refreshKey:number;onRetry:()=>void}) {
  const {data,loading,error}=useApiResource<Edition>("/api/v1/"+api+"/edition?"+
    new URLSearchParams({day:row.day,slot:row.slot,version:String(row.version)}),refreshKey);
  return <article>
    <h3><FileText size={17} aria-hidden/> {slots[row.slot]} · V{row.version}</h3>
    <Metadata item={row}/>
    <details><summary>导入时间与原文指纹</summary>
      <p>{stamp(row.imported_at)} · SHA-256</p><code>{row.digest}</code></details>
    {loading?<LoadingBlock rows={3}/>:error?<ErrorBlock message={error} onRetry={onRetry}/>:data && <BriefingBody content={data.content}/>}
  </article>;
}

type Capture = {
  slot:Slot; capture_version:number; source_version:number|null; research_version:number|null;
  message_id:string; message_url?:string; source:string; published_at:string; acquired_at:string; content:string;
  missing:Record<string,string>; raw_sha256:string;
};
const evidence:Record<string,string> = {
  event_at:"资料截止时间",source_id:"期次标识",source_version:"源版本",fact_sources:"事实来源",baseline:"晨报基线"
};

function Captured({item}:{item:Capture}) {
  return <article>
    <h3>{slots[item.slot]} · 抓取 {item.capture_version}</h3>
    <strong className="brief-warning">原文待核验 · 仅供阅读，不用于研究或基线</strong>
    <details><summary>查看抓取信息与待核项</summary>
      <dl>
        <div><dt>原发布时间</dt><dd>{stamp(item.published_at)}</dd></div>
        <div><dt>实际获取</dt><dd>{stamp(item.acquired_at)}</dd></div>
        <div><dt>源版本</dt><dd>{item.source_version ? "V"+item.source_version : "未知"}</dd></div>
        <div><dt>原消息</dt><dd><a href={item.message_url??item.source} target="_blank" rel="noopener noreferrer">{item.message_url?"打开原消息":"打开原会话"}</a> · {item.message_id}</dd></div>
      </dl>
      {Object.entries(item.missing).map(([field,reason])=><p key={field}>{evidence[field]} · {reason}</p>)}
      <p>原始字节 SHA-256</p><code>{item.raw_sha256}</code>
    </details>
    <BriefingBody content={item.content}/>
  </article>;
}

function Daily({targetDate:day,refreshKey,onRetry}:Props) {
  const [slot,setSlot]=useState<Slot>("08:00");
  const [version,pick]=useState(0);
  const [reload,bump]=useState(0);
  const [editing,edit]=useState(false);
  const [notice,notify]=useState("");
  const [compare,toggle]=useState(false);
  const launch=useRef<HTMLButtonElement>(null);
  const {data,error,loading}=useApiResource<History>("/api/v1/"+api+"?day="+day,refreshKey+reload);
  const archive=useApiResource<Capture[]>("/api/v1/"+api+"/archive?day="+day,refreshKey+reload);
  const pending=archive.data?.filter(c=>c.research_version == null)??[];
  const captures=pending.filter(c=>c.slot===slot);
  const list=data?.rows.filter(r=>r.slot===slot)??[];
  const row=list.find(r=>r.version===version)??list[0];
  const baseline=data?.rows.find(r=>r.slot==="08:00" && r.version===row?.baseline);
  function close() {edit(false);requestAnimationFrame(()=>launch.current?.focus())}
  function done(result:Result) {
    close();pick(result.version);bump(x=>x+1);toggle(false);
    notify((result.duplicate?"原文重复，已定位至":"已导入 ")+slots[slot]+" V"+result.version);
  }
  return <section className="briefings">
    <div className="brief-bar"><div><h2>每日投资简报</h2><p>{day} · 新加坡时间（UTC+8）</p></div>
      {!editing && data?.can_import && <button ref={launch} className="primary-button" onClick={()=>{edit(true);notify("")}}>
        <Upload size={16} aria-hidden/> 导入{slots[slot]}</button>}</div>
    <div className="brief-slots">{(Object.keys(slots) as Slot[]).map(s=>{
      const latest=data?.rows.find(r=>r.slot===s);
      return <button key={s} disabled={editing} aria-pressed={slot===s} onClick={()=>{setSlot(s);pick(0);notify("");toggle(false)}}>
        <b>{s}</b> {slots[s]}<small>{!data?"—":latest?"研究版 V"+latest.version:pending.some(c=>c.slot===s)?"原文待核验":"未导入"}</small>
      </button>;
    })}</div>
    {notice && <p role="status" className="brief-note">{notice}</p>}
    {!editing && (archive.loading ? <LoadingBlock rows={1}/> : archive.error ?
      <ErrorBlock message={archive.error} onRetry={onRetry}/> : captures.length>0 &&
      <div className="brief-originals brief-captures">{captures.map(item=>
        <Captured item={item} key={slot+item.capture_version}/>)}</div>)}
    {editing ? <ImportForm day={day} slot={slot} done={done} cancel={close}/> :
      loading ? <LoadingBlock rows={4}/> : error ? <ErrorBlock message={error} onRetry={onRetry}/> :
      !row ? (archive.loading || archive.error || captures.length) ? null : <div className="brief-empty">当日{slots[slot]}尚未导入。{!data?.can_import?"当前为只读模式。":""}</div> : <>
        <div className="brief-actions">
          <label>查看版本 <select value={row.version} onChange={e=>{pick(Number(e.target.value));toggle(false);notify("")}}>
            {list.map(r=><option key={r.version} value={r.version}>V{r.version} · {stamp(r.acquired_at)}</option>)}</select></label>
          {slot==="14:00" && (baseline?<button aria-pressed={compare} onClick={()=>toggle(!compare)}>
            {compare?"收起":"对照"}晨报 V{baseline.version}</button>:<span className="brief-warning">比较基线缺失 · 导入时无可用晨报</span>)}
        </div>
        <BriefingReview key={row.day+row.slot+row.version} edition={row} writable={!!data?.can_import} refreshKey={refreshKey}/>
        <div className="brief-originals">
          {compare && baseline && <Original key={"base"+baseline.version} row={baseline} refreshKey={refreshKey} onRetry={onRetry}/>}
          <Original key={slot+row.version} row={row} refreshKey={refreshKey} onRetry={onRetry}/>
        </div>
      </>}
  </section>;
}

export default function Briefings(props:Props) {
  return <Daily key={props.targetDate} {...props}/>;
}
