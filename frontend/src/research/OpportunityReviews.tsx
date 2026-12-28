import {lazy, Suspense, useEffect, useRef, useState, type FormEvent} from "react";
import {postLocal, useApiResource} from "../api";
import {ErrorBlock, LoadingBlock} from "../components/Shared";
import "./evidence.css";
import "./simulationPlan.css";
import "./opportunityReviews.css";
const Journal=lazy(()=>import("./Journal"));
const scenarios={bear:"悲观",base:"基准",bull:"乐观"};

const root = "accounts/opportunity-reviews";
const horizons = {short:"短线",medium:"中期",core:"长期核心"};
const results = {pending:"待验证",good:"符合预期",poor:"未达预期"};
const causes = {unclear:"尚未确定",research:"研究错误",decision:"决策错误",execution:"执行偏差",external:"外部事件"};
const judgments = {good:"判断合理",poor:"判断欠妥"};
type Link = {
  decision:{id:number;snapshot:{action:{reason:string;gates:{exit:{note:string}}};budget_version:number;
    reservation:{amount:string;loss:string;base:string}|null}};
  plan:{id:number;snapshot:{terms:{invalidation:string;exit_price:string}}}|null;
  events:{id:number;kind:string;snapshot:{event:{ref:string;quantity?:number;price?:string;fee?:string}}}[];
};
type Case = {symbol:string;traded:boolean;links:Link[];opportunity:{version:number;item:{
  estimate?:unknown;asset_id:string;horizon:keyof typeof horizons;as_of:string;due:string;thesis:string;uncertainty:string;
}}};
type Note = {realized_scenario?:keyof typeof scenarios|null;judgment:keyof typeof judgments;reasoning:string;discipline:string;outcome:keyof typeof results;
  evidence:string;cause:keyof typeof causes;lesson:string;proposal:string|null};
type Snapshot = {case:Case;note:Note;day:string};
type Row = {id:number;version:number;snapshot:Snapshot};
type Board = {ledger_present?:boolean;unavailable:number;today:string;cases:Case[];history:Row[];week:{
  start:string;end:string;ids:number[];traded:number;pending:number;proposals:number;
}};
const keyOf = (c:Case)=>JSON.stringify([c.opportunity.item.asset_id,c.opportunity.item.horizon,c.opportunity.version]);
const label = (c:Case)=>[c.symbol,horizons[c.opportunity.item.horizon],"V"+c.opportunity.version,c.traded?"模拟成交":"未交易"].join(" · ");

function LinkWarning({count}:{count:number}) {
  if (!count) return null;
  return <p role="alert">有 {count} 个机会版本缺失或与账本不一致，已暂停相关复盘编辑。请核对研究库和分户账本的备份。已保存的复盘仍可在个人知识库查阅。</p>;
}

function Basis({subject:c}:{subject:Case}) {
  const item = c.opportunity.item;
  return <div className="learning-basis">
    <strong>{label(c)}</strong>
    <p>观察日 {item.as_of} · 目标日 {item.due}</p>
    <div>{item.thesis}</div>
    <p>不确定性 · {item.uncertainty}</p>
    {!c.links.length && <p>此版本无关联决策或预算。</p>}
    {c.links.map(({decision,plan,events})=>{
      const {action,budget_version,reservation:r} = decision.snapshot;
      return <div key={decision.id+"-"+plan?.id} className="learning-link">
        <b>决策 #{decision.id} · {action.reason}</b>
        <p>{r ? "预算 V"+budget_version+" · 投入上限 "+r.amount+" "+r.base+" · 预计损失 "+r.loss+" "+r.base : "未绑定在途预算"}</p>
        <p>退出与证伪 · {action.gates.exit.note}</p>
        {plan && <p>计划 #{plan.id} · 止损 {plan.snapshot.terms.exit_price} · {plan.snapshot.terms.invalidation}</p>}
        {events.filter(e=>e.kind==="fill" || e.kind==="reduce").map(({id,kind,snapshot:{event:e}})=><p key={id}>
          {kind==="reduce" ? "减仓" : "买入"} {e.ref} · {e.quantity} 股 × {e.price} 美元 · 费用 {e.fee} 美元
        </p>)}
      </div>;
    })}
  </div>;
}

function ReviewNote({snapshot}:{snapshot:Snapshot}) {
  const n = snapshot.note;
  return <>
    <Basis subject={snapshot.case}/>
    <dl className="learning-note">
      <dt>{judgments[n.judgment]}</dt><dd>{n.reasoning}</dd>
      <dt>执行纪律</dt><dd>{n.discipline}</dd>
      <dt>{results[n.outcome]}</dt><dd>{n.evidence}</dd>
      <dt>主要归因</dt><dd>{causes[n.cause]}</dd>
      <dt>经验</dt><dd>{n.lesson}</dd>
      {n.realized_scenario && <><dt>实际情景</dt><dd>{scenarios[n.realized_scenario]}</dd></>}
      {n.proposal && <><dt>原始提案</dt><dd>{n.proposal}</dd></>}
    </dl>
  </>;
}

function Editor({subject,history,today,done}:{subject:Case;history:Row[];today:string;done:()=>void}) {
  const [preview,setPreview] = useState<(Snapshot & {token:string})|null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const top = useRef<HTMLFormElement>(null);
  const {item,version} = subject.opportunity;
  const early = today<item.due;
  const prior = history[0]?.snapshot.note;
  useEffect(()=>{if(preview) top.current?.scrollIntoView({block:"start"});},[preview]);
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = new FormData(e.currentTarget);
    setBusy(true);setError("");
    try {
      if (preview) {
        await postLocal(root+"/confirm",{token:preview.token});
        done();
      } else {
        setPreview(await postLocal<Snapshot & {token:string}>(root+"/preview",{
          ...Object.fromEntries(fields),asset_id:item.asset_id,horizon:item.horizon,opportunity_version:version,
          previous:history[0]?.version ?? 0,proposal:String(fields.get("proposal")).trim() || null,
          realized_scenario:fields.get("realized_scenario")||null,
          outcome:early ? "pending" : fields.get("outcome"),
        }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
      setPreview(null);
    } finally {setBusy(false);}
  }
  return <>
    <form onSubmit={submit} ref={top}>
      <fieldset disabled={busy || !!preview} hidden={!!preview}>
        <Basis subject={subject}/>
        <div className="learning-fields">
          <label>原始判断<select name="judgment" required defaultValue={prior?.judgment ?? ""}>
            <option disabled value="">选择评价</option>
            {Object.entries(judgments).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select></label>
          <label>主要归因<select name="cause" defaultValue={prior?.cause}>
            {Object.entries(causes).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select></label>
          <label>结果评价<select disabled={early} name="outcome" defaultValue={early?"pending":prior?.outcome}>
            {Object.entries(results).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select></label>
        </div>
        {!early && !!item.estimate && <label>核实的实际情景（选填）<select name="realized_scenario" defaultValue={prior?.realized_scenario??""}>
          <option value="">尚未分类</option>
          {Object.entries(scenarios).map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select></label>}
        {early && <p>目标日 {item.due} 前，结果保持待验证。</p>}
        <div className="learning-fields learning-text">
          <label>判断依据<textarea name="reasoning" defaultValue={prior?.reasoning} required maxLength={600}/></label>
          <label>执行纪律与偏差<textarea name="discipline" defaultValue={prior?.discipline} required maxLength={600}/></label>
          <label>结果依据或待验证事项<textarea name="evidence" defaultValue={prior?.evidence} required maxLength={600}/></label>
          <label>本次经验<textarea name="lesson" defaultValue={prior?.lesson} required maxLength={600}/></label>
        </div>
        <label>策略修订提案（选填）<textarea name="proposal" defaultValue={prior?.proposal ?? ""} maxLength={600}/></label>
        <p>提案仅供人工审批，不会自动修改策略。</p>
      </fieldset>
      {preview && <>
        <h4>核对复盘 · 第 {(history[0]?.version ?? 0)+1} 版</h4>
        <ReviewNote snapshot={preview}/>
        <p>首次保存会将分户账本升级到版本 8，建议先备份。</p>
      </>}
      {error && <p role="alert">{error}</p>}
      <div className="ev-actions">
        <button className="primary-button" disabled={busy}>{preview?"确认保存复盘":"预览复盘"}</button>
        {preview && <button type="button" disabled={busy} onClick={()=>setPreview(null)}>返回修改</button>}
      </div>
    </form>
    {history.map(r=><details key={r.id}>
      <summary>{r.snapshot.day} · 复盘 V{r.version} · {results[r.snapshot.note.outcome]}</summary>
      <ReviewNote snapshot={r.snapshot}/>
    </details>)}
  </>;
}

function Panel({refreshKey=0}:{refreshKey?:number}) {
  const [week,setWeek] = useState("");
  const [weekly,setWeekly] = useState(false);
  const [selected,select] = useState("");
  const [count,reload] = useState(0);
  const [saved,notify] = useState(false);
  const {data,loading,error} = useApiResource<Board>("/api/v1/"+root+(week?"?day="+week:""),count+refreshKey);
  if (loading) return <LoadingBlock rows={1}/>;
  if (!data) return <ErrorBlock message={error ?? "复盘不可用"} onRetry={()=>reload(n=>n+1)}/>;
  if (data.ledger_present === false) return <p>
    尚未建立分户账本。<a href="/holdings">前往真实持仓登记账户</a>，再回来记录复盘。
  </p>;
  const subject = data.cases.find(c=>keyOf(c)===selected) ?? data.cases[0];
  const summary = data.week;
  const ids = new Set(summary.ids);
  return <>
    <LinkWarning count={data.unavailable}/>
    <div className="ev-tools">
      <button aria-pressed={!weekly} onClick={()=>setWeekly(false)}>逐笔复盘</button>
      <button aria-pressed={weekly} onClick={()=>setWeekly(true)}>周复盘</button>
      <button onClick={()=>{notify(false);reload(n=>n+1);}}>刷新复盘</button>
    </div>
    {weekly ? <>
      <label className="learning-date">选择周内日期<input type="date" value={week||data.today} max={data.today} onChange={e=>setWeek(e.target.value)}/></label>
      <h3>{summary.start} 至 {summary.end}</h3>
      <p>按新加坡时间统计。每个机会版本仅计入本周最后一次复盘。</p>
      <dl className="sim-totals">
        <div><dt>模拟成交</dt><dd>{summary.traded}</dd></div>
        <div><dt>未交易</dt><dd>{ids.size-summary.traded}</dd></div>
        <div><dt>待验证</dt><dd>{summary.pending}</dd></div>
        <div><dt>待审批提案</dt><dd>{summary.proposals}</dd></div>
      </dl>
      {!ids.size && <p>所选周暂无复盘。</p>}
      {data.history.filter(r=>ids.has(r.id)).map(r=><article key={r.id}>
        <h4>{r.snapshot.day} · 复盘 #{r.id} · V{r.version}</h4>
        <ReviewNote snapshot={r.snapshot}/>
      </article>)}
    </> : subject ? <>
      {saved && <p role="status">复盘已保存，可在周复盘中查看。</p>}
      <label>选择机会版本（全部期限）<select value={keyOf(subject)} onChange={e=>{select(e.target.value);notify(false);}}>
        {data.cases.map(c=><option key={keyOf(c)} value={keyOf(c)}>{label(c)}</option>)}
      </select></label>
      <Editor key={keyOf(subject)} subject={subject} today={data.today}
        history={data.history.filter(r=>keyOf(r.snapshot.case)===keyOf(subject))}
        done={()=>{notify(true);select(keyOf(subject));reload(n=>n+1);}}/>
    </> : data.unavailable ? <a href="/research/knowledge">查看已保存的复盘 ↗</a> : <p>请先在机会池保存判断。</p>}
  </>;
}

export default function OpportunityReviews() {
  const [open,toggle] = useState(false);
  return <section className="sim-plan learning">
    <button aria-expanded={open} onClick={()=>toggle(!open)}>{open?"收起机会复盘":"机会复盘与周报"}</button>
    {open && <Panel/>}
  </section>;
}

export function ReviewPage({refreshKey}:{refreshKey:number}) {
  return <section className="evidence">
    <div className="ev-heading"><h2>认知复盘</h2><a href="/wealth">返回投资总览</a></div>
    <div className="sim-plan learning"><Panel refreshKey={refreshKey}/></div>
  </section>;
}

export function KnowledgePage({refreshKey,onRetry}:{refreshKey:number;onRetry:()=>void}) {
  const [query,setQuery] = useState("");
  const {data,loading,error} = useApiResource<Board>("/api/v1/"+root,refreshKey);
  if (loading) return <LoadingBlock rows={2}/>;
  if (!data) return <ErrorBlock message={error ?? "无法读取复盘记录"} onRetry={onRetry}/>;
  if (data.ledger_present === false) return <section className="evidence learning">
    <div className="ev-heading"><h2>个人知识库</h2><a href="/wealth">返回投资总览</a></div>
    <p>投资日记、投资原则和复盘案例保存在分户账本中。</p>
    <a className="secondary-button" href="/holdings">前往真实持仓登记账户</a>
  </section>;
  const seen=new Set<string>();
  const sources=data.history.map(r=>{
    const key=keyOf(r.snapshot.case);
    const latest=!seen.has(key);
    seen.add(key);
    return {id:r.id,title:"#"+r.id+" · "+label(r.snapshot.case),proposal:r.snapshot.note.proposal,latest};
  });
  const term = query.trim().toLowerCase();
  const rows = data.history.filter(({snapshot:s}) =>
    [label(s.case),s.case.opportunity.item.thesis,s.note.lesson,s.note.reasoning,s.note.proposal]
      .some(value=>value?.toLowerCase().includes(term)));
  return <section className="evidence learning">
    <div className="ev-heading"><h2>个人知识库</h2><a href="/wealth">返回投资总览</a></div>
    <Suspense fallback={<LoadingBlock rows={1}/>}><Journal sources={sources} refreshKey={refreshKey}/></Suspense>
    <h3>复盘案例</h3>
    <LinkWarning count={data.unavailable}/>
    <p>按保存版本查阅复盘经验，展开可核对当时的判断与成交记录。</p>
    <div className="ev-tools">
      <label>检索复盘<input type="search" placeholder="标的、判断、经验或提案"
        value={query} onChange={e=>setQuery(e.target.value)}/></label>
      <small aria-live="polite">{rows.length} 条记录</small>
    </div>
    {!data.history.length ? <p>还没有保存的记录。<a href="/research/reviews">开始复盘</a></p>
      : !rows.length && <p>没有匹配的复盘，请尝试其他关键词。</p>}
    {rows.map(({id,version,snapshot:s})=><details className="learning-entry" key={id}>
      <summary>#{id} · {label(s.case)} · {s.day} · 复盘 V{version}<strong>{s.note.lesson}</strong></summary>
      <ReviewNote snapshot={s}/>
    </details>)}
  </section>;
}
