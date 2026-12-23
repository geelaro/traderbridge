import { ReviewLedger } from "../holdings/LedgerRows";
import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { submitLocal, useApiResource } from "../api";
import { decimal, kinds, type Balance, type Entry } from "../holdings/book";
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
type Note = Pick<Balance, "quantity" | "basis" | "realized"> & {
  id: number; day: string; created_at: string; fields: Record<Field, string>;
};
type Card = Balance & { reviews: Note[] };
type Book = { items: Card[]; revision: number; target_date: string; history: Entry[] };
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
        await submitLocal("decision-cards", {symbol: card.symbol, day: book.target_date,
          revision: book.revision, previous_id: last?.id ?? 0, fields: values});
        saved();
      } catch (err) { setError((err as Error).message); setBusy(false); }
    }}>
      <header><h2 id="review-title">{card.symbol} · 记录复盘</h2>
        <button type="button" className="icon-button" aria-label="关闭" onClick={close} disabled={busy}><X size={18}/></button>
      </header>
      <p>复盘日期 {book.target_date} · 保存为新版本，保留原记录。</p>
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

function Review({book, card, quote, saved}: {book: Book; card: Card; quote?: Quote; saved: () => void}) {
  const [editing, setEditing] = useState(false);
  const rows = book.history.filter(row => row.symbol === card.symbol);
  const latest = card.reviews[0];
  const amount = (n: number | null) => money(n, card.currency);
  const value = quote?.close == null ? null : quote.close * card.quantity;
  const pnl = value == null ? null : value - card.basis;
  const active = card.quantity > 0;
  return <article>
    <SectionHeader title={card.symbol} subtitle={card.name + " · " + card.currency + (active ? "" : " · 已清仓")}>
      <button className="primary-button" onClick={()=>setEditing(true)}>记录复盘</button>
    </SectionHeader>
    <Metrics items={active ? {
      持有数量: decimal(card.quantity), 成本均价: decimal(card.basis / card.quantity, 2),
      持仓市值: amount(value), 浮动盈亏: <ToneValue tone={signedTone(pnl)}>{amount(pnl)}</ToneValue>,
      已实现毛盈亏: amount(card.realized),
    } : {首次记录: rows[rows.length-1].day, 清仓日期: card.last_day, 已实现毛盈亏: amount(card.realized)}}/>
    {active && <p className="ledger-note">{quote?.close != null ?
      shortDate(quote.price_date)+" 收盘 "+amount(quote.close) : "暂无有效收盘价"}
      {quote?.adjusted_pe != null && <> · 调整后市盈率 {quote.adjusted_pe.toFixed(2)} 倍 · 隐含利润年增速 {percent(quote.implied_growth_pct,2)}
        <br/>按 2026 年第三季度财务快照、持有 5 年、要求年回报 10% 和期末 25 倍市盈率测算。</>}
    </p>}
    {active && quote?.close != null && quote.adjusted_pe != null &&
      <Scenario close={quote.close} pe={quote.adjusted_pe}/>}
    <section className="workspace-section">
      <SectionHeader title="投资判断" subtitle={latest ? "最近复盘 "+latest.day : "暂无复盘"}/>
      {latest ? <Notes note={latest}/> : <p className="ledger-note">记录持有或卖出的理由、关键假设和失效条件，便于下次对照。</p>}
    </section>
    <section className="workspace-section">
      <SectionHeader title="真实持仓流水" subtitle="仅显示截至分析日期的有效记录"/>
      <ReviewLedger key={card.symbol+book.target_date} symbol={card.symbol} day={book.target_date} revision={book.revision} saved={saved}/>
      <Records headers={["日期","类型","数量","单价","佣金及费用","已实现毛盈亏"]} rows={rows.map(row=>[
        row.day, kinds[row.kind], decimal(row.quantity), decimal(row.price,2),
        decimal(row.fee,2), amount(row.realized),
      ])}/>
    </section>
    {!!latest && <section className="workspace-section">
      <SectionHeader title="复盘记录" subtitle={card.reviews.length+" 个版本"}/>
      {card.reviews.map(note => <details key={note.id}>
        <summary>{note.day} · {note.fields.reason}</summary>
        <p className="ledger-note">保存于 {note.created_at} UTC · 数量 {decimal(note.quantity)} · 成本 {amount(note.basis)} · 已实现盈亏 {amount(note.realized)}</p>
        <Notes note={note}/>
      </details>)}
    </section>}
    {editing && <Editor card={card} book={book} close={()=>setEditing(false)} saved={saved}/>}
  </article>;
}

export default function DecisionCards({targetDate, refreshKey, onRetry}: ViewProps) {
  const [version, setVersion] = useState(0);
  const [symbol, setSymbol] = useState(() => new URLSearchParams(location.search).get("symbol") ?? "");
  const [archive, setArchive] = useState(false);
  const {data,loading,error} = useApiResource<Book>("/api/v1/decision-cards?date="+targetDate,refreshKey+version);
  const quotes = useApiResource<{items:Quote[];revision:number}>(
    data?.items.some(p=>p.quantity) ? "/api/v1/decision-cards/valuations?date="+targetDate : null, refreshKey+version);
  if (loading) return <LoadingBlock/>;
  if (!data) return <ErrorBlock message={error ?? "复盘卡不可用"} onRetry={onRetry}/>;
  const held = data.items.filter(p=>p.quantity>0);
  const closed = data.items.filter(p=>!p.quantity);
  const archived = !held.length || (archive && !!closed.length);
  const items = archived ? closed : held;
  const card = items.find(c=>c.symbol===symbol) ?? items[0];
  const stale = quotes.data && quotes.data.revision !== data.revision;
  return <section className="reviews">
    <SectionHeader title="真实持仓复盘卡" subtitle={"截至 "+data.target_date}>
      <a className="secondary-button" href="/holdings">管理真实持仓</a>
    </SectionHeader>
    {!card ? <EmptyState title="截至该日暂无真实持仓记录" detail="请先录入期初持仓或买入流水，或选择其他分析日期。"/> : <>
      <div className="review-toolbar">
        <div className="segmented-control" role="group" aria-label="持仓范围">
          <button className={archived?"":"active"} disabled={!held.length} aria-pressed={!archived}
            onClick={()=>setArchive(false)}>持有中 {held.length}</button>
          <button className={archived?"active":""} disabled={!closed.length} aria-pressed={archived}
            onClick={()=>setArchive(true)}>已清仓 {closed.length}</button>
        </div>
        <select aria-label="复盘标的" value={card.symbol} onChange={e=>setSymbol(e.target.value)}>
          {items.map(c=><option key={c.symbol} value={c.symbol}>{c.symbol} · {c.name}</option>)}
        </select>
        <button className="text-command" onClick={()=>window.print()}>打印 / 保存 PDF</button>
      </div>
      {(quotes.error || stale) && !archived && <ErrorBlock message={quotes.error ?? "持仓已变化，请刷新"} onRetry={onRetry}/>}
      <Review key={card.symbol} card={card} book={data} saved={()=>setVersion(v=>v+1)}
        quote={stale ? undefined : quotes.data?.items.find(q=>q.symbol===card.symbol)}/>
    </>}
  </section>;
}
