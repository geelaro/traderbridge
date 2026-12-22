import {useRef, useState, type FormEvent} from "react";
import {postLocal, useApiResource} from "../api";
import {ErrorBlock, LoadingBlock} from "../components/Shared";

const root="accounts/journal";
type Entry={id:number;kind:"diary"|"rule";subject:string;version:number;review_id:number|null;
  recorded_at:string;snapshot:{text:string;minutes?:number;reason?:string;effective:string;restore?:number}};
type Book={today:string;history:Entry[]};
type Source={id:number;title:string;proposal:string|null;latest:boolean};
type Preview=Entry["snapshot"] & {subject:string;previous:number;token:string;review_id:number|null};
const tabs={diary:"投资日记",rule:"投资原则",report:"周期报告"};
type Tab=keyof typeof tabs;
const periods={week:"周复盘",month:"月度策略",quarter:"季度评估",year:"年度能力审计"};
const scenarios=["悲观","基准","乐观"];
const causes:Record<string,string>={unclear:"尚未确定",research:"研究错误",decision:"决策错误",execution:"执行偏差",external:"外部事件"};
type Period={
  start:string;end:string;minutes:number;diaries:Entry[];changes:Entry[];counts:Record<string,number>;
  reviews:{id:number;snapshot:{case:{symbol:string};note:{lesson:string;reasoning:string;discipline:string}}}[];
  causes:Record<string,number>;rates:number[][];issue:string|null;early:number;unverified:number;samples:number;
};
type Results={points:{day:string}[];metrics:{twr:number|null;benchmark:number|null;drawdown:number|null}|null;issues:string[]};
const pct=(n:number|null)=>n==null?"—":(100*n).toFixed(2)+"%";

function Performance({start,end}:{start:string;end:string}) {
  const [symbol,setSymbol]=useState("SPY");
  const {data,error,loading}=useApiResource<Results>("/api/v1/accounts/performance?start="+start+"&end="+end+"&benchmark="+symbol,0);
  return <>
    <div className="ev-heading"><h4>投资账户表现 · {symbol}</h4>
      <select aria-label="报告基准" value={symbol} onChange={e=>setSymbol(e.target.value)}>
        {["SPY","QQQ","SMH"].map(s=><option key={s}>{s}</option>)}
      </select>
    </div>
    {loading && <p role="status">读取同期表现…</p>}
    {error && <p role="alert">{error}</p>}
    {data?.metrics && <p>{data.points[0].day} 至 {data.points[data.points.length-1].day} · 时间加权收益 {pct(data.metrics.twr)}
     　{symbol} 价格收益 {pct(data.metrics.benchmark)}　最大回撤 {pct(data.metrics.drawdown)}</p>}
    {data?.issues.map(t=><p key={t}>{t}</p>)}
    <small>使用当前账本中区间内的最新估值版本。</small> <a href="/wealth">查看收益归因</a>
  </>;
}

function Report({today}:{today:string}) {
  const content=useRef<HTMLElement>(null);
  const [period,choose]=useState<keyof typeof periods>("week");
  const [day,change]=useState(today);
  const {data:r,loading,error}=useApiResource<Period>("/api/v1/"+root+"/report?period="+period+"&day="+(day||today),0);
  return <>
    <div className="learning-fields learning-text">
      <label>报告周期<select value={period} onChange={e=>choose(e.target.value as keyof typeof periods)}>
        {Object.entries(periods).map(([k,v])=><option key={k} value={k}>{v}</option>)}
      </select></label>
      <label>截止日期<input type="date" max={today} value={day} onChange={e=>change(e.target.value)}/></label>
    </div>
    {loading && <LoadingBlock rows={2}/>}
    {error && <p role="alert">{error}</p>}
    {r && <>
      <article ref={content}>
      <h3>{periods[period]} · {r.start} 至 {r.end}</h3>
      <p>{r.diaries.length} 篇日记 · 研究 {r.minutes} 分钟 · {r.reviews.length} 个复盘案例 · {r.changes.length} 次原则变更</p>
      {period!=="week" && r.start!==r.end && <Performance start={r.start} end={r.end}/>}
      <h4>判断与结果</h4>
      {["good","poor"].map(k=><p key={k}>{k==="good"?"判断合理":"判断欠妥"}　符合预期 {r.counts[k+"_good"]??0}　未达预期 {r.counts[k+"_poor"]??0}　待验证 {r.counts[k+"_pending"]??0}</p>)}
      <p>{Object.entries(r.causes).map(([k,v])=>causes[k]+" "+v).join(" · ")}</p>
      <h4>情景概率复核</h4>
      <p>已核实 {r.samples} · 未到期 {r.early} · 到期未分类 {r.unverified}</p>
      {r.issue && <p role="alert">{r.issue}</p>}
      {r.rates.map(([forecast,actual,low,high],i)=><p key={i}>{scenarios[i]}　平均预测 {pct(forecast)}　实际 {pct(actual)}　95% 区间 {pct(low)} 至 {pct(high)}</p>)}
      {!r.samples && <p>暂无到期且已核实的三情景样本。</p>}
      {period==="quarter" && <p>季度核对 · 哪些研究投入改变了判断？对照交易偏差和回撤，记录下季度要保留或停用的方法。</p>}
      {period==="year" && <p>年度核对 · 对照原始判断、实际情景与错误归因，复查哪些能力可重复，哪些结论仍缺样本。</p>}
      {r.reviews.map(({id,snapshot:s})=><div className="learning-link" key={id}>
        <b>{s.case.symbol} · 复盘 #{id}　{s.note.lesson}</b>
        <p>判断依据 · {s.note.reasoning}</p><p>执行纪律 · {s.note.discipline}</p>
      </div>)}
      {[...r.diaries,...r.changes].map(e=><p key={e.id}>{e.snapshot.effective} · {e.kind==="rule"?e.subject:e.snapshot.minutes+" 分钟"}　{e.snapshot.text}</p>)}
      </article>
      <button type="button" onClick={()=>{
        const article=content.current;
        if(!article || article.querySelector('[role="status"]')) return;
        const text=Array.from(article.querySelectorAll("h3, h4, p, b, small"))
          .map(node=>node.textContent?.trim()).filter(Boolean).join("\n");
        if(!text) return;
        const url=URL.createObjectURL(new Blob([text],{type:"text/plain;charset=utf-8"}));
        const link=document.createElement("a");
        link.href=url;link.download=periods[period]+"-"+r.end+".txt";link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
      }}>下载本期笔记</button>
    </>}
  </>;
}

function Writer({book,rule,sources,done}:{book:Book;rule:boolean;sources:Source[];done:()=>void}) {
  const [day,date]=useState(book.today);
  const [subject,name]=useState("");
  const [preview,review]=useState<Preview|null>(null);
  const [error,warn]=useState("");
  const [busy,wait]=useState(false);
  const kind=rule?"rule":"diary";
  const key=rule?subject.trim():day;
  const rows=book.history.filter(r=>r.kind===kind && r.subject===key);
  const latest=rows[0];
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f=new FormData(e.currentTarget);
    warn("");wait(true);
    try {
      if(preview) {
        await postLocal(root+"/confirm",{token:preview.token,approve:rule && f.has("approve")});
        done();
      } else {
        const source=String(f.get("source")||"");
        const payload=rule?{subject:key,reason:f.get("reason"),
          ...(source.startsWith("v")?{restore:Number(source.slice(1))}:{review_id:Number(source)})}
          :{day,text:f.get("text"),minutes:Number(f.get("minutes")),review_id:Number(source)||null};
        review(await postLocal<Preview>(root+"/preview",{kind,previous:latest?.version??0,...payload}));
      }
    } catch(err) {warn(err instanceof Error?err.message:"无法保存，请重试");review(null)}
    finally {wait(false)}
  }
  return <form onSubmit={submit}>
    <fieldset disabled={busy||!!preview} hidden={!!preview}>
      {rule?<label>原则名称<input required maxLength={64} list="journal-subjects" value={subject} onChange={e=>name(e.target.value)}/>
        <datalist id="journal-subjects">{[...new Set(book.history.filter(r=>r.kind==="rule").map(r=>r.subject))].map(s=><option key={s}>{s}</option>)}</datalist>
      </label>:<label>日记日期<input required type="date" value={day} max={book.today} onChange={e=>date(e.target.value)}/></label>}
      {latest && <p>现有 V{latest.version} · {latest.snapshot.text}</p>}
      <div key={key}>
        <label>{rule?"提案或历史版本":"关联复盘（选填）"}<select required={rule} name="source" defaultValue={!rule?latest?.review_id??"":""}>
          <option value="">{rule?"选择最新提案或恢复旧版":"不关联"}</option>
          {rule && rows.slice(1).map(r=><option key={r.id} value={"v"+r.version}>恢复 V{r.version} · {r.snapshot.text}</option>)}
          {sources.filter(s=>!rule || (s.latest && s.proposal)).map(s=><option key={s.id} value={s.id}>{s.title}{rule?" · "+s.proposal:""}</option>)}
        </select></label>
        {rule?<label>采用或恢复的理由<textarea required maxLength={600} name="reason"/></label>:<>
          <label>研究用时（分钟）<input type="number" min="0" max="1440" required name="minutes" defaultValue={latest?.snapshot.minutes}/></label>
          <label>今天学到了什么<textarea name="text" maxLength={600} required defaultValue={latest?.snapshot.text}/></label>
        </>}
      </div>
    </fieldset>
    {preview && <div className="learning-basis" aria-live="polite">
      <b>{preview.subject} · V{preview.previous+1}</b><p>{preview.text}</p>
      <p>{rule?preview.reason:preview.minutes+" 分钟"}{preview.review_id?" · 复盘 #"+preview.review_id:""}</p>
      <p>首次保存将分户账本升级至版本 11，请先备份。原有版本保留。</p>
      {rule && <label><input name="approve" required type="checkbox"/> 我批准此原则自 {preview.effective} 生效，仅用于人工复盘。</label>}
    </div>}
    {error && <p role="alert">{error}</p>}
    <div className="ev-actions">
      <button disabled={busy} className="primary-button">{preview?rule?"确认批准原则":"确认保存日记":rule?"预览原则":"预览日记"}</button>
      {preview && <button type="button" disabled={busy} onClick={()=>review(null)}>返回修改</button>}
    </div>
  </form>;
}

export default function Journal({sources,refreshKey}:{sources:Source[];refreshKey:number}) {
  const [tab,change]=useState<Tab>("diary");
  const [count,reload]=useState(0);
  const [query,search]=useState("");
  const {data,loading,error}=useApiResource<Book>("/api/v1/"+root,count+refreshKey);
  if(loading) return <LoadingBlock rows={1}/>;
  if(!data) return <ErrorBlock message={error??"无法读取日记"} onRetry={()=>reload(n=>n+1)}/>;
  const records=data.history.filter(r=>r.kind===tab && [r.subject,r.snapshot.text,r.snapshot.reason].some(t=>t?.includes(query.trim())));
  return <div className="journal">
    <div className="ev-tools">{Object.entries(tabs).map(([k,v])=><button key={k} aria-pressed={k===tab} onClick={()=>{change(k as Tab);search("")}}>{v}</button>)}</div>
    {tab==="report"?<Report today={data.today}/>:<>
      <details className="learning-entry" key={tab}><summary>{tab==="rule"?"采用提案或恢复旧版":"撰写或修订日记"}</summary>
        <Writer book={data} rule={tab==="rule"} sources={sources} done={()=>reload(n=>n+1)}/>
      </details>
      <label>检索{tabs[tab]}<input type="search" value={query} onChange={e=>search(e.target.value)}/></label>
      {!records.length && <p>暂无匹配的{tabs[tab]}记录。</p>}
      {records.map(r=><details className="learning-entry" key={r.id}>
        <summary>{r.subject} · V{r.version} · {r.kind==="diary"?r.snapshot.minutes+" 分钟":r.snapshot.effective+" 生效"}
          <strong>{r.snapshot.text}</strong></summary>
        <p>{r.snapshot.reason}　{r.review_id?"复盘 #"+r.review_id:""}　{r.snapshot.restore?"恢复自 V"+r.snapshot.restore:""}</p>
        <small>保存于 {r.recorded_at.slice(0,19).replace("T"," ")} 新加坡时间</small>
      </details>)}
    </>}
  </div>;
}
