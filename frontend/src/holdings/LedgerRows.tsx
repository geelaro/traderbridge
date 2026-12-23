import { useState } from "react";
import { submitLocal, useApiResource } from "../api";
import { Records } from "../components/Records";
import { ErrorBlock, LoadingBlock, ToneValue } from "../components/Shared";
import { signedTone } from "../format";
import { decimal, kinds, type Book, type Entry } from "./book";
import { EntryDialog } from "./EntryDialog";

export function LedgerRows({book,rows,sales,saved,onRetry}:{
  book:Book;rows:Entry[];sales?:Map<number,string>;saved:(message:string)=>void;onRetry:()=>void;
}) {
  const [original, setOriginal] = useState<Entry>();
  const [historyId, setHistoryId] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inspected = rows.find(r=>r.id===historyId);
  const balancesBySymbol = new Map(book.balances.map(p => [p.symbol,p]));
  async function undo(row: Entry, revision: number) {
    if (!window.confirm("撤销 " + row.symbol + " 在 " + row.day + " 的" + kinds[row.kind] + "记录？持仓和盈亏将重新计算。")) return;
    setBusy(true);
    try {
      await submitLocal("holdings", { kind: "undo", symbol: row.symbol, entry_id: row.id, revision });
      saved(row.symbol+" 流水 #"+row.id+" 已撤销");
    } catch (err) {
      setError((err as Error).message);
    } finally { setBusy(false); }
  }
  return <>
    {inspected?.edits?.length ? <div className="entry-versions" id="entry-versions">
      <div className="holding-actions"><strong>{inspected.symbol} · 流水 #{inspected.id} 修改历史</strong>
        <button type="button" className="text-command" onClick={()=>setHistoryId(undefined)}>收起</button>
      </div>
      {inspected.edits.map((edit,i)=><p key={i}>
        {new Date(edit.changed_at).toLocaleString("zh-CN")} 修改前 · {edit.day} · {kinds[edit.kind]} {edit.quantity}
        {" × "}{edit.price} · 费用 {edit.fee}
      </p>)}
    </div> : null}
    {error && <ErrorBlock message={error} onRetry={onRetry}/>}
    <Records headers={["标的", "日期", "类型", "数量", "单价", "佣金及费用", "已实现毛盈亏", "操作"]}
      rows={rows.map(row => {
        const balance = balancesBySymbol.get(row.symbol);
        const realized = sales ? sales.get(row.id) : row.realized;
        return [<>{row.symbol}<small>{balance?.currency ?? book.choices.find(a => a.symbol === row.symbol)?.currency}</small></>,
          row.day, kinds[row.kind], decimal(row.quantity), decimal(row.price, 2),
          decimal(row.fee, 2), realized == null || !balance || balance.currency==="XXX" ? "—" :
            <ToneValue tone={signedTone(Number(realized))}>{typeof realized==="string" ? realized : decimal(realized,2)}</ToneValue>,
          <div className="holding-actions">
            {row.cancelled ? "已撤销" : row.editable && balance ?
              <button className="text-command" disabled={busy} aria-label={"修改 "+row.symbol+" 流水 "+row.id}
                onClick={()=>{setOriginal(row);}}>修改</button> : "已记录"}
            {!row.cancelled && balance?.last_id === row.id && balance.listed && row.editable &&
              <button className="text-command" disabled={busy} onClick={() => undo(row, book.revision)}>撤销</button>}
            {!!row.edits?.length && <button className="text-command" aria-expanded={historyId===row.id}
              onClick={()=>setHistoryId(historyId===row.id ? undefined : row.id)}>历史 ({row.edits.length})</button>}
          </div>];
      })}/>
      {original && balancesBySymbol.has(original.symbol) && <EntryDialog key={original.id} book={book}
        initial={original.symbol} original={original} close={()=>setOriginal(undefined)}
        saved={()=>saved(original.symbol+" 流水 #"+original.id+" 已修改，持仓和盈亏已重新计算")}/>}
  </>;
}

export function ReviewLedger({symbol,day,revision,saved}:{symbol:string;day:string;revision:number;saved:()=>void}) {
  const [open,toggle]=useState(false);
  const {data,error,loading}=useApiResource<Book>(open?"/api/v1/holdings":null, revision);
  return <div className="ledger">
    <button className="text-command" aria-expanded={open} onClick={()=>toggle(!open)}>
      {open?"收起流水管理":"管理流水与更正记录"}
    </button>
    {open && (loading?<LoadingBlock/>:!data || data.revision!==revision?
      <ErrorBlock message={error??"流水已变化，请刷新复盘"} onRetry={saved}/>:
      <LedgerRows book={data} rows={data.history.filter(r=>r.symbol===symbol && r.day<=day)}
        saved={saved} onRetry={saved}/>)}
  </div>;
}
