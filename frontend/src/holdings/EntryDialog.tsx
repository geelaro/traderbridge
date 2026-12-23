import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { submitLocal } from "../api";
import { localToday, money } from "../format";
import { decimal, kinds, type Book, type Entry, type Kind } from "./book";

export function EntryDialog({ book, initial, close, saved, original }: {
  book: Book; initial: string; close: () => void; saved: () => void; original?: Entry;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [symbol, setSymbol] = useState(initial);

  const balance = book.balances.find(p => p.symbol === symbol);
  const held = balance?.quantity ?? 0;
  const sellOnly = balance?.listed && !balance.eligible && held > 0;
  const asset = original || sellOnly ? balance! : book.choices.find(a => a.symbol === symbol)!;
  const [revision] = useState(book.revision);
  const [kind, setKind] = useState<Kind>(original?.kind ?? (sellOnly ? "sell" : balance ? "buy" : "opening"));
  const [day, setDay] = useState(()=>original?.day ?? localToday());
  const [quantity, setQuantity] = useState(original ? String(original.quantity) : "");
  const [price, setPrice] = useState(original ? String(original.price) : "");
  const [fee, setFee] = useState(String(original?.fee ?? 0));
  const active = original ? book.history.filter(r=>r.symbol===symbol && !r.cancelled) : [];
  const index = active.findIndex(r=>r.id===original?.id);
  const earliest = original ? active[index+1]?.day : balance?.last_day;
  const latest = active[index-1]?.day ?? localToday();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const selling = kind === "sell";
  const opening = kind === "opening";
  const remaining = held + Number(quantity) * (selling ? -1 : 1);
  const amount = Number(quantity) * Number(price) + Number(fee) * (selling ? -1 : 1);
  useEffect(() => { dialog.current?.showModal(); }, []);

  function selectAsset(next: string) {
    setSymbol(next);
    setKind(book.balances.some(p => p.symbol === next) ? "buy" : "opening");
    setQuantity(""); setPrice(""); setFee("0"); setError("");
  }

  return <dialog ref={dialog} className="watch-editor ledger-editor" aria-labelledby="entry-title"
    onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
    <form onSubmit={async e => {
      e.preventDefault();
      if (busy || (!original && sellOnly && !selling)) return;
      setBusy(true);
      try {
        await submitLocal(original ? "holdings/correct" : "holdings",
          { symbol, revision, kind, day, quantity, price, fee, entry_id: original?.id });
        saved();
      } catch (err) {
        setError((err as Error).message);
        setBusy(false);
      }
    }}>
      <header><h2 id="entry-title">{original ? "修改流水 · "+symbol : sellOnly ? "记录卖出" : "录入持仓"}</h2>
        <button type="button" className="icon-button" aria-label="关闭" disabled={busy} onClick={close}><X size={18}/></button>
      </header>
      {original ? <>
        <div className="ledger-note">原记录 #{original.id} · {original.day} · {kinds[original.kind]} {decimal(original.quantity)}
          {" × "}{decimal(original.price,2)} · 费用 {decimal(original.fee,2)} {asset.currency}</div>
        <div className="segmented-control" role="group" aria-label="记录类型">
          {(Object.keys(kinds) as Kind[]).map(k=>
            <button type="button" key={k} className={kind===k ? "active" : ""} aria-pressed={kind===k}
              disabled={!asset.eligible && k!=="sell"} onClick={()=>{setKind(k); setError("");}}>{kinds[k]}</button>)}
        </div>
      </> : sellOnly ? <div>
        <strong>{symbol} · {asset.currency}</strong>
        <p className="ledger-note">该标的暂不可加仓，仅可记录已有持仓的卖出。</p>
      </div> : <>
        <label>观察列表<select value={symbol} onChange={e => selectAsset(e.target.value)}>
          {book.choices.map(a => <option key={a.symbol} value={a.symbol}>{a.symbol} · {a.name} ({a.currency})</option>)}
        </select></label>
        <div className="segmented-control" role="group" aria-label="记录类型">
          {(Object.keys(kinds) as Kind[]).filter(k => held ? k !== "opening" : k !== "sell").map(k =>
            <button type="button" key={k} className={kind === k ? "active" : ""} aria-pressed={kind === k}
              onClick={() => { setKind(k); setError(""); }}>{kinds[k]}</button>)}
        </div>
      </>}
      {!original && balance && !held && !opening && <p className="ledger-note">
        {day===balance.last_day ? "同日买回，延续原持仓周期。" : "跨日重新买入，开启新的持仓周期。"}
      </p>}
      <label>{opening ? "持仓日期" : "成交日期"}<input type="date" required min={earliest} max={latest}
        value={day} onChange={e => setDay(e.target.value)}/></label>
      <div className="entry-fields">
        <label>数量<input type="number" step="0.000001" min="0.000001" max={selling && !original ? held : undefined} required
          value={quantity} onChange={e => setQuantity(e.target.value)}/></label>
        <label>{opening ? "期初均价（不含费）" : "成交单价"}（{asset.currency}）
          <input type="number" step="0.000001" min="0.000001" required value={price} onChange={e => setPrice(e.target.value)}/></label>
      </div>
      <label>佣金及费用合计（{asset.currency}）<input type="number" required step="0.000001" min="0"
        value={fee} onChange={e => setFee(e.target.value)}/></label>
      <p className="ledger-note">单价不含费用。费用按本笔总额填写，只在累计总盈亏中扣除。</p>
      {original ? <p className="ledger-note">日期须保持流水先后顺序。保存后会重算这笔及后续交易的持仓成本和盈亏，原记录可在修改历史中查看。</p> :
      <div className="ledger-note">当前持有 {decimal(held)}
        {selling && <button type="button" className="text-command" onClick={() => setQuantity(String(held))}>全部卖出</button>}
        {quantity && <> · 记录后 {decimal(remaining)}</>}
        {quantity && price && <> · {selling ? "净收入" : "含费总支出"} {asset.currency === "XXX" ? decimal(amount, 2) : money(amount, asset.currency)}</>}
      </div>}
      {error && <div role="alert">{error}</div>}
      <footer>{original ? <button type="button" className="text-command" disabled={busy} onClick={close}>取消</button>
        : <span className="ledger-note">仅本地记账，不会下单</span>}<button className="primary-button" disabled={busy}>
        {busy ? "保存中…" : original ? "保存修改" : "保存记录"}</button></footer>
    </form>
  </dialog>;
}
