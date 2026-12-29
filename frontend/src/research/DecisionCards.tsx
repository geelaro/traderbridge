import "./timeline.css";
import { ReviewDay, type Day } from "../holdings/Intraday";
import { ReviewLedger } from "../holdings/LedgerRows";
import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { submitLocal, useApiResource } from "../api";
import { decimal, accountKinds as kinds, type Entry, type AccountKind } from "../holdings/book";
import { money, percent, shortDate, signedTone } from "../format";
import { Metrics, Records } from "../components/Records";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader, ToneValue } from "../components/Shared";
import type { ViewProps } from "../components/AnalysisView";

const labels = {
  thesis: "核心投资逻辑", growth: "增长假设", advantage: "竞争优势", valuation: "估值隐含预期",
  indicators: "确认指标", invalidation: "逻辑失效条件", sizing: "仓位管理",
  reason: "本次判断及理由", outcome: "后续结果",
};
type Field = keyof typeof labels;
const fields = Object.keys(labels) as Field[];
type Note = {
  id:number; symbol:string; cycle_id:number; day:string; created_at:string; fields:Record<Field,string>;
  quantity:string; basis:string; realized:string; fees:string|null; legacy:boolean;
};
type Result = {fees:string; cumulative:string|null};
type Card = Result & {
  cycle_id:number; symbol:string; name:string; currency:string; opened:string; closed_on:string|null;
  quantity:string; average:string|null; basis:string; value:string|null; floating:string|null; realized:string;
  holding_days:number; entry_ids:number[]; sales:[number,string][]; quote:Quote|null;
  reviews:Note[]; previous_id:number; intraday:{days:Day[];totals:{net:string}};
};
type Summary = {symbol:string;currency:string;historical:Result;current:Result;combined:Result;intraday:{net:string}};
type Book = {
  account?:string; archive?:boolean; items:Card[]; revision:number; target_date:string; history:Entry[]; summaries:Summary[];
  pending:Note[]; writable:boolean; orphaned:(Day & {currency:string})[];
};
type Quote = {
  symbol: string; price_date: string | null; close: number | null;
  adjusted_pe: number | null; implied_growth_pct: number | null;
};

function Editor({card, book, close, saved}: {card: Card; book: Book; close: () => void; saved: () => void}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const last = card.reviews[0];
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} className="watch-editor review-editor" aria-labelledby="review-title"
    onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
    <form onSubmit={async e => {
      e.preventDefault();
      if (busy) return;
      const values = Object.fromEntries(new FormData(e.currentTarget));
      if (!String(values.reason).trim()) { setError("请填写本次判断及理由"); return; }
      setBusy(true);
      try {
        await submitLocal(book.account?"accounts/"+book.account+"/cycles":"decision-cards", {symbol: card.symbol, day: book.target_date,
          revision: book.revision, cycle_id: card.cycle_id, previous_id: card.previous_id, fields: values});
        saved();
      } catch (err) { setError((err as Error).message); setBusy(false); }
    }}>
      <header><h2 id="review-title">{card.symbol} · 记录复盘</h2>
        <button type="button" className="icon-button" aria-label="关闭" onClick={close} disabled={busy}><X size={18}/></button>
      </header>
      <p>建仓 {card.opened} · 复盘日期 {book.target_date} · 保存为新版本，保留原记录。</p>
      {fields.map(key => <label key={key}>{labels[key]}{key === "reason" && "（必填）"}
        <textarea name={key} required={key === "reason"} rows={2} maxLength={3000}
          defaultValue={key === "reason" || key === "outcome" ? "" : last?.fields[key] ?? ""}/>
      </label>)}
      {error && <div role="alert">{error}</div>}
      <footer><button type="button" className="text-command" disabled={busy} onClick={close}>取消</button>
        <button className="primary-button" disabled={busy}>{busy ? "保存中…" : "保存复盘"}</button></footer>
    </form>
  </dialog>;
}

function Notes({note}: {note: Note}) {
  return <dl className="review-notes">
    {fields.filter(key => note.fields[key]).map(key =>
      <div key={key}><dt>{labels[key]}</dt><dd>{note.fields[key]}</dd></div>)}
  </dl>;
}

function Scenario({close, pe}: {close:number; pe:number}) {
  const [price, setPrice] = useState(String(close));
  const [years, setYears] = useState("5");
  const [rate, setRate] = useState("10");
  const [exit, setExit] = useState("25");
  const valid = +price > 0 && +years > 0 && Number.isInteger(+years) && rate !== "" && +rate > -100 && +exit > 0;
  const growth = valid ? ((1 + +rate / 100) * ((pe * +price / close) / +exit) ** (1 / +years) - 1) * 100 : null;
  return <details className="review-scenario">
    <summary>调整估值假设</summary>
    <div className="research-form">
      <label>测算股价<input type="number" value={price} onChange={e=>setPrice(e.target.value)}/></label>
      <label>持有年数<input type="number" value={years} onChange={e=>setYears(e.target.value)}/></label>
      <label>要求年回报（%）<input type="number" value={rate} onChange={e=>setRate(e.target.value)}/></label>
      <label>期末市盈率<input type="number" value={exit} onChange={e=>setExit(e.target.value)}/></label>
      <output>隐含年增速 {percent(growth,2)}</output>
    </div>
    <p className="ledger-note">测算不改变账本。要保留假设，请在复盘中填写估值隐含预期。</p>
  </details>;
}

function result(value:string|null) {
  if(value==null) return "缺少报价";
  return <ToneValue tone={signedTone(Number(value))}>{Number(value)>0?"+":""}{value}</ToneValue>;
}

function Snapshot({note, inTimeline=false}:{note:Note; inTimeline?:boolean}) {
  return <details className="cycle-note">
    <summary>{inTimeline ? "复盘" : note.symbol+" · "+note.day} · {note.fields.reason}</summary>
    <p className="ledger-note">保存于 {note.created_at} UTC · {note.legacy?"旧版快照":"周期 #"+note.cycle_id}
      {" · "}数量 {note.quantity} · 成本 {note.basis} · 已实现 {note.realized}
      {note.fees!=null && " · 费用 "+note.fees}</p>
    <Notes note={note}/>
  </details>;
}

function CycleTimeline({card, rows, asOf}: {card:Card; rows:Entry[]; asOf:string}) {
  const [expanded, setExpanded] = useState(false);
  const end = card.closed_on ?? asOf;
  const days = new Map<string, {orders: Map<string, number>; notes: Note[]}>();
  function events(day: string) {
    if (!days.has(day)) days.set(day, {orders: new Map(), notes: []});
    return days.get(day)!;
  }
  events(card.opened);
  events(end);
  for (const row of rows) {
    const orders = events(row.day).orders;
    const label = kinds[row.kind as AccountKind] ?? row.kind;
    orders.set(label, (orders.get(label) ?? 0) + 1);
  }
  for (const note of card.reviews) events(note.day).notes.push(note);
  const dates = [...days.keys()].sort().reverse();
  const limit = 6;
  return <section className="workspace-section">
    <SectionHeader title="持仓时间轴" subtitle={`周期 #${card.cycle_id} · ${rows.length} 笔流水 · ${card.reviews.length} 次复盘`}/>
    <ol className="cycle-events">
      {dates.map((day,index) => {
        const {orders, notes} = events(day);
        return <li key={day} className={!expanded && index >= limit ? "earlier-event" : undefined}>
          <time dateTime={day}>{day}</time>
          <div className="cycle-body">
            <div className="cycle-marks">
              {day === card.opened && <strong>建仓</strong>}
              {[...orders].map(([label,count]) => <span key={label}>{label} {count} 笔</span>)}
              {day === end && <strong>{card.closed_on ? "已清仓" : "持有中"}</strong>}
            </div>
            {notes.map(note => <Snapshot key={String(note.legacy)+note.id} note={note} inTimeline/>)}
          </div>
        </li>;
      })}
    </ol>
    {dates.length > limit && <button className="text-command timeline-toggle" aria-expanded={expanded}
      onClick={() => setExpanded(!expanded)}>{expanded ? "收起时间轴" : `查看更早的 ${dates.length-limit} 个日期`}</button>}
  </section>;
}

function Review({book,card,saved}:{book:Book;card:Card;saved:()=>void}) {
  const [editing,setEditing]=useState(false);
  const ids=new Set(card.entry_ids);
  const rows=book.history.filter(row=>ids.has(row.id));
  const sales=new Map(card.sales);
  const latest=card.reviews[0];
  const quote=card.quote;
  const dates=card.opened+" 至 "+(card.closed_on??book.target_date)+" · "+card.holding_days+" 天";
  return <article>
    <SectionHeader title={card.symbol+" · "+card.currency} subtitle={dates}>
      {book.writable && <button className="primary-button" onClick={()=>setEditing(true)}>记录复盘</button>}
    </SectionHeader>
    <Metrics items={card.closed_on ? {
      最终净盈亏:result(card.cumulative), 已实现毛盈亏:result(card.realized), 交易费用:card.fees,
      "做 T 净收益":result(card.intraday.totals.net),
    } : {
      累计盈亏:result(card.cumulative), 持有数量:decimal(Number(card.quantity)), 成本均价:card.average,
      持仓市值:card.value, 浮动盈亏:result(card.floating), 已实现毛盈亏:result(card.realized), 交易费用:card.fees,
    }}/>
    {!card.closed_on && <p className="ledger-note">{quote?.close!=null?
      shortDate(quote.price_date)+" 收盘 "+money(quote.close,card.currency):"暂无有效收盘价"}
      {quote?.adjusted_pe!=null && <> · 调整后市盈率 {quote.adjusted_pe.toFixed(2)} 倍 · 隐含利润年增速 {percent(quote.implied_growth_pct,2)}
        <br/>按 2026 年第三季度财务快照、持有 5 年、要求年回报 10% 和期末 25 倍市盈率测算。</>}
    </p>}
    {quote?.close!=null && quote.adjusted_pe!=null && <Scenario close={quote.close} pe={quote.adjusted_pe}/>}
    <section className="workspace-section">
      <SectionHeader title="投资判断" subtitle={latest?"最近复盘 "+latest.day:"暂无复盘"}/>
      {latest?<Notes note={latest}/>:<p className="ledger-note">记录建仓依据、执行偏差与后续结果。</p>}
    </section>
    <CycleTimeline card={card} rows={rows} asOf={book.target_date}/>
    <section className="workspace-section">
      <SectionHeader title="真实持仓流水" subtitle={"周期 #"+card.cycle_id+" · "+rows.length+" 笔"}/>
      {!book.account && !book.archive && <ReviewLedger ids={ids} revision={book.revision} saved={saved}/>}
      <Records headers={["日期","类型","数量","单价","交易费用","已实现毛盈亏"]} rows={rows} renderRow={row=>[
        row.day,kinds[row.kind as AccountKind],decimal(Number(row.quantity)),decimal(Number(row.price),2),decimal(Number(row.fee),2),sales.get(row.id),
      ]}/>
    </section>
    <section className="workspace-section trip-board">
      <SectionHeader title="做 T 明细" subtitle={"净收益 "+card.intraday.totals.net+" · 仅作归因，已计入交易结果"}/>
      {!card.intraday.days.length && <p className="ledger-note">此周期没有可配对的成交。</p>}
      {card.intraday.days.map(d=><ReviewDay key={d.day} day={d} currency={card.currency}
        account={book.account} writable={book.writable} revision={book.revision} saved={saved}/>)}
    </section>
    {editing && <Editor card={card} book={book} close={()=>setEditing(false)} saved={saved}/>}
  </article>;
}

type Tab="open"|"closed"|"summary";

function SummaryView({book,select}:{book:Book;select:(c:Card)=>void}) {
  const currencies=[...new Set(book.summaries.map(s=>s.currency))];
  return <>{currencies.map(currency=><section key={currency} className="workspace-section">
    <SectionHeader title={currency==="XXX"?"币种待核对":currency} subtitle="按原币核算 · 做 T 仅作归因"/>
    <Records headers={["标的","历史净盈亏","当前净盈亏","合计净盈亏","交易费用","做 T 净收益","周期明细"]}
      rows={book.summaries.filter(s=>s.currency===currency)} renderRow={s=>{
        const cycles=book.items.filter(c=>c.symbol===s.symbol);
        return [s.symbol,result(s.historical.cumulative),result(s.current.cumulative),
          result(s.combined.cumulative),<>{s.combined.fees}<small>历史 {s.historical.fees} · 当前 {s.current.fees}</small></>,result(s.intraday.net),
          <div className="cycle-links">{cycles.map(c=><button key={c.cycle_id} className="text-command"
            onClick={()=>select(c)}>{c.opened} · {c.closed_on?"已清仓":"持有中"}</button>)}</div>];
      }}/>
  </section>)}</>;
}

function CycleBook({book,focus,saved}:{book:Book;focus?:number;saved:(id?:number)=>void}) {
  const open=book.items.filter(c=>!c.closed_on);
  const closed=book.items.filter(c=>c.closed_on).reverse();
  const query=new URLSearchParams(location.search);
  const initial=query.get("symbol");
  const selected=book.items.find(c=>c.cycle_id===focus);
  const beginClosed=selected ? !!selected.closed_on : query.get("tab")==="closed" || !open.length ||
    (!open.some(c=>c.symbol===initial) && closed.some(c=>c.symbol===initial));
  const [tab,switchTab]=useState<Tab>(beginClosed?"closed":"open");
  const [id,pick]=useState<number|undefined>(focus);
  const items=tab==="closed"?closed:open;
  const card=items.find(c=>c.cycle_id===id)??items.find(c=>c.symbol===initial)??items[0];
  function select(c:Card) {
    pick(c.cycle_id);
    switchTab(c.closed_on?"closed":"open");
  }
  const tabs:Record<Tab,string>={open:"持仓复盘 "+open.length,closed:"历史周期 "+closed.length,summary:"标的汇总"};
  return <>
    {(book.pending.length>0 || book.orphaned.length>0) && <details className="cycle-note">
      <summary>待核对 · {book.pending.length} 条复盘、{book.orphaned.length} 日配对</summary>
      <p className="ledger-note">原流水已变化或旧记录跨越多个周期。以下记录保留原值，未自动归入其他周期。</p>
      {book.pending.map(n=><Snapshot key={String(n.legacy)+n.id} note={n}/>)}
      {book.orphaned.map(o=><ReviewDay key={o.symbol+o.day} day={o} currency={o.currency}
        account={book.account} writable={book.writable} revision={book.revision} saved={()=>saved(card?.cycle_id)}/>)}
    </details>}
    {!book.items.length?<EmptyState title="截至该日暂无真实持仓记录" detail="请先录入持仓或切换分析日期。"/>:<>
      <div className="review-toolbar">
        <div className="segmented-control" role="group" aria-label="复盘范围">
          {(Object.keys(tabs) as Tab[]).map(k=><button key={k} aria-pressed={tab===k} className={tab===k?"active":""}
            onClick={()=>switchTab(k)}>{tabs[k]}</button>)}
        </div>
        {tab!=="summary" && card && <select aria-label="选择持仓周期" value={card.cycle_id} onChange={e=>pick(Number(e.target.value))}>
          {items.map(c=><option key={c.cycle_id} value={c.cycle_id}>{c.symbol} · {c.opened} 至 {c.closed_on??"持有中"}</option>)}
        </select>}
        <button className="text-command" onClick={()=>window.print()}>打印 / 保存 PDF</button>
      </div>
      {tab==="summary"?<SummaryView book={book} select={select}/>:<>
        {tab==="closed" && closed.length>0 && <Records headers={["标的","建仓日","清仓日","持有天数","已实现毛盈亏","费用","最终净盈亏"]}
          rows={closed} renderRow={c=>[<button className="text-command" aria-pressed={card===c} onClick={()=>select(c)}>
            {c.symbol} · {c.currency} #{c.cycle_id}</button>,c.opened,c.closed_on,c.holding_days,result(c.realized),c.fees,result(c.cumulative)]}/>}
        {card?<Review key={card.cycle_id} card={card} book={book} saved={()=>saved(card.cycle_id)}/>:
          <p className="ledger-note">{tab==="open"?"当前没有持仓。":"截至该日没有已清仓周期。"}</p>}
      </>}
    </>}
  </>;
}

export default function DecisionCards({targetDate,refreshKey,onRetry}:ViewProps) {
  const [version,reload]=useState(0);
  const [focus,remember]=useState<{day:string;id:number}>();
  const sources=useApiResource<{enabled:boolean;accounts:{account:string;broker:string;alias:string}[]}>(
    "/api/v1/decision-cards/sources",refreshKey);
  const [choice,choose]=useState(new URLSearchParams(location.search).get("account"));
  const accounts=sources.data?.accounts??[];
  const account=choice===""?"":(accounts.find(a=>a.account===choice)??accounts[0])?.account??"";
  const archive=!!sources.data?.enabled && !account;
  const url=account?"/api/v1/accounts/"+account+"/cycles?day=":"/api/v1/decision-cards/cycles?date=";
  const {data,loading,error}=useApiResource<Book>(sources.data?url+targetDate:null,refreshKey+version);
  return <section className="reviews">
    <SectionHeader title="真实持仓复盘卡" subtitle={"截至 "+targetDate}>
      <a className="secondary-button" href="/holdings">管理真实持仓</a>
    </SectionHeader>
    {sources.data?.enabled && <div className="book-tools">
      <select aria-label="复盘账户" value={account} onChange={e=>{choose(e.target.value);remember(undefined)}}>
        {accounts.map(a=><option key={a.account} value={a.account}>{a.broker} · {a.alias}</option>)}
        <option value="">原手工记录（只读）</option>
      </select>
      {archive && <span>原记录保留归户前的历史。请在真实持仓页归户后继续复盘。</span>}
    </div>}
    {sources.error?<ErrorBlock message={sources.error} onRetry={onRetry}/>:
      sources.loading || loading || (data && (data.account??"")!==account)?<LoadingBlock/>:
      !data?<ErrorBlock message={error??"复盘卡不可用"} onRetry={onRetry}/>:
      <CycleBook key={targetDate+account} book={archive?{...data,writable:false,archive:true}:data}
        focus={focus?.day===targetDate?focus.id:undefined}
        saved={id=>{remember(id?{day:targetDate,id}:undefined);reload(v=>v+1)}}/>}
  </section>;
}
