import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { submitLocal } from "../api";
import { localToday, money } from "../format";
import { decimal, kinds, type Book, type Kind } from "./book";

export function EntryDialog({ book, initial, close, saved }: {
  book: Book; initial: string; close: () => void; saved: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [symbol, setSymbol] = useState(initial);

  const balance = book.balances.find(p => p.symbol === symbol);
  const held = balance?.quantity ?? 0;
  const sellOnly = balance?.listed && !balance.eligible && held > 0;
  const asset = sellOnly ? balance : book.choices.find(a => a.symbol === symbol)!;
  const [kind, setKind] = useState<Kind>(sellOnly ? "sell" : held ? "buy" : "opening");
  const [day, setDay] = useState(localToday);
  const [quantity, setQuantity] = useState("");
  const [price, setPrice] = useState("");
  const [fee, setFee] = useState("0");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const selling = kind === "sell";
  const opening = kind === "opening";
  const remaining = held + Number(quantity) * (selling ? -1 : 1);
  const amount = Number(quantity) * Number(price) + Number(fee) * (selling ? -1 : 1);
  useEffect(() => { dialog.current?.showModal(); }, []);

  function selectAsset(next: string) {
    setSymbol(next);
    setKind(book.balances.some(p => p.symbol === next && p.quantity) ? "buy" : "opening");
    setQuantity(""); setPrice(""); setFee("0"); setError("");
  }

  return <dialog ref={dialog} className="watch-editor ledger-editor" aria-labelledby="entry-title"
    onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
    <form onSubmit={async e => {
      e.preventDefault();
      if (busy || (sellOnly && !selling)) return;
      setBusy(true);
      try {
        await submitLocal("holdings", { symbol, revision: book.revision, kind, day, quantity, price, fee });
        saved();
      } catch (err) {
        setError((err as Error).message);
        setBusy(false);
      }
    }}>
      <header><h2 id="entry-title">{sellOnly ? "记录卖出" : "录入持仓"}</h2>
        <button type="button" className="icon-button" aria-label="关闭" disabled={busy} onClick={close}><X size={18}/></button>
      </header>
      {sellOnly ? <div>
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
      <label>{opening ? "持仓日期" : "成交日期"}<input type="date" required min={balance?.last_day} max={localToday()}
        value={day} onChange={e => setDay(e.target.value)}/></label>
      <div className="entry-fields">
        <label>数量<input type="number" step="0.000001" min="0.000001" max={selling ? held : undefined} required
          value={quantity} onChange={e => setQuantity(e.target.value)}/></label>
        <label>{opening ? "期初均价（不含费）" : "成交单价"}（{asset.currency}）
          <input type="number" step="0.000001" min="0.000001" required value={price} onChange={e => setPrice(e.target.value)}/></label>
      </div>
      <label>佣金及费用合计（{asset.currency}）<input type="number" required step="0.000001" min="0"
        value={fee} onChange={e => setFee(e.target.value)}/></label>
      <p className="ledger-note">单价不含费用。费用按本笔总额填写，只在累计总盈亏中扣除。</p>
      <div className="ledger-note">当前持有 {decimal(held)}
        {selling && <button type="button" className="text-command" onClick={() => setQuantity(String(held))}>全部卖出</button>}
        {quantity && <> · 记录后 {decimal(remaining)}</>}
        {quantity && price && <> · {selling ? "净收入" : "含费总支出"} {asset.currency === "XXX" ? decimal(amount, 2) : money(amount, asset.currency)}</>}
      </div>
      {error && <div role="alert">{error}</div>}
      <footer><span className="ledger-note">仅本地记账，不会下单</span><button className="primary-button" disabled={busy}>
        {busy ? "保存中…" : "保存记录"}</button></footer>
    </form>
  </dialog>;
}
