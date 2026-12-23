import { useState } from "react";
import { Plus } from "lucide-react";
import { submitLocal, useApiResource } from "../api";
import type { ViewProps } from "../components/AnalysisView";
import { Metrics, Records } from "../components/Records";
import { ErrorBlock, LoadingBlock, SectionHeader, ToneValue } from "../components/Shared";
import { percent, positionActionText, signedTone } from "../format";
import type { PositionItem, PositionsResponse } from "../types";
import { decimal, kinds, type Balance, type Book, type Entry } from "./book";
import { ImportLab } from "./ImportLab";
import { EntryDialog } from "./EntryDialog";
import { Intraday } from "./Intraday";
import { AccountPortfolio } from "./AccountPortfolio";

type Quotes = Record<string, { day: string; close: number }>;
type Valuation = {
  revision: number; quotes: Quotes; issues: string[];
  marks: Record<string, { adjusted: string | null; cumulative: string | null; fees: string }>;
  fees: Record<string, string>;
  totals: Record<string, string | null>;
};

function exactMoney(value: string | null | undefined, currency: string) {
  if (value == null || currency === "XXX") return "—";
  const [whole, cents] = value.replace(/^-/, "").split(".");
  return (value.startsWith("-") ? "-" : "") + (currency === "USD" ? "$" : "¥")
    + whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + "." + cents;
}

function cumulative(value: string | null | undefined, currency: string) {
  if (value == null) return "—";
  return <ToneValue tone={signedTone(value === "0.00" ? 0 : value.startsWith("-") ? -1 : 1)}>
    {exactMoney(value,currency)}
  </ToneValue>;
}

function reference(item?: PositionItem) {
  if (!item || item.direction === "UNKNOWN" || item.status === "数据不可用") return "数据不足";
  const direction = item.direction === "LONG" ? "多头" : item.direction === "SHORT" ? "空头" : "空仓";
  const action = item.action === "hold" ? (item.direction === "FLAT" ? "观望" : "持有") : positionActionText(item.action);
  return <>{direction} · {action}
    <small>{item.strategy}</small>
    {item.direction === "LONG" && item.stop_price != null &&
      <small className={item.near_stop ? "near" : ""}>{item.near_stop && ((item.distance_pct ?? 0) < 0 ? "低于" : "临近")}参考止损 {item.stop_price.toFixed(2)}</small>}
  </>;
}

function money(value: number | null, currency: string) {
  if (value == null || currency === "XXX") return "—";
  return value.toLocaleString("en-US", { style: "currency", currency, currencyDisplay: "narrowSymbol" });
}

function gain(value: number | null, currency: string) {
  return <ToneValue tone={signedTone(value)}>{money(value, currency)}</ToneValue>;
}

function CurrencyGroup({ balances, signals, loading, valuation, pricing, edit }: {
  valuation: Valuation | null; pricing: boolean;
  balances: Balance[]; signals: Map<string, PositionItem>; loading: boolean; edit: (symbol: string) => React.ReactNode;
}) {
  const currency = balances[0].currency;
  const positions = balances.filter(p => p.quantity > 0).map(p => {
    const signal = signals.get(p.symbol);
    const quote = valuation?.quotes[p.symbol];
    const price = quote && quote.day >= p.last_day ? quote.close : null;
    const value = price == null ? null : price * p.quantity;
    return { ...p, signal, quote, price, value, pnl: value == null ? null : value - p.basis };
  });
  const basis = positions.reduce((n, p) => n + p.basis, 0);
  const realized = balances.reduce((n, p) => n + p.realized, 0);
  const missing = positions.filter(p => p.value == null).length;
  const total = missing ? null : positions.reduce((n, p) => n + (p.value ?? 0), 0);
  return <section className="workspace-section">
    <SectionHeader title={currency === "CNY" ? "人民币 · CNY" : currency === "USD" ? "美元 · USD" : "币种待核对"} subtitle={positions.length + " 项持仓"} />
    <Metrics items={{
      累计总盈亏: cumulative(valuation?.totals[currency], currency),
      持仓市值: money(total, currency), 持仓成本: money(basis, currency),
      浮动盈亏: gain(total == null ? null : total - basis, currency), 已实现毛盈亏: gain(realized, currency),
      累计佣金及费用: exactMoney(valuation?.fees[currency], currency),
    }}/>
    {!!missing && <p className="ledger-note">{pricing ? "正在获取收盘价…" :
      missing + " 项缺少有效收盘价，暂不汇总市值、浮动盈亏和累计总盈亏。"}</p>}
    {!!positions.length && <Records headers={["标的 / 数量", "摊薄成本价", "收盘价", "市值 / 币种内占比", "累计总盈亏", "策略持仓", "操作"]}
      rows={positions.map(p => [
        <>{p.symbol} · {decimal(p.quantity)}<small>{p.name}</small></>,
        <><strong>{exactMoney(valuation?.marks[p.symbol]?.adjusted, currency)}</strong>
          <small>均价 {money(p.basis / p.quantity, currency)}</small></>,
        <>{p.price == null ? "—" : decimal(p.price, 2)}<small>{p.quote?.day}</small></>,
        <>{money(p.value, currency)}<small>{total && p.value != null ? percent(p.value / total * 100) : "—"}</small></>,
        <><strong>{cumulative(valuation?.marks[p.symbol]?.cumulative, currency)}</strong>
          <small>浮动 {gain(p.pnl, currency)} {p.pnl == null ? "" : percent(p.pnl / p.basis * 100, 2, true)}</small>
          <small>已实现毛盈亏 {gain(p.realized, currency)}</small>
          <small>累计费用 {exactMoney(valuation?.marks[p.symbol]?.fees, currency)}</small></>,
        loading ? "计算中…" : reference(p.signal),
        <div className="holding-actions">{edit(p.symbol)}
          <a href={"/research/cards?symbol="+encodeURIComponent(p.symbol)} aria-label={"复盘 "+p.symbol}>复盘</a>
        </div>,
      ])}/>}
  </section>;
}

export default function HoldingsPage({ refreshKey, onRetry }: ViewProps) {
  const [version, setVersion] = useState(0);
  const ledger = useApiResource<Book>("/api/v1/holdings", refreshKey + version);
  const [view, setView] = useState<"positions" | "funds" | "manual">("positions");
  const manual = view === "manual";
  const accounts = !!ledger.data?.account_books && !manual;
  const showManual = !!ledger.data && !accounts;
  const quotes = useApiResource<Valuation>(showManual ? "/api/v1/holdings/valuation" : null, refreshKey + version);
  const oldServer = showManual && (quotes.error === "Not Found" || !!quotes.error?.includes("(404)"));
  const legacy = useApiResource<Quotes>(oldServer ? "/api/v1/holdings/quotes" : null, refreshKey + version);
  const outdated = oldServer || !!(quotes.data && !quotes.data.fees);
  const valuation: Valuation | null = outdated && ledger.data
    ? { revision: ledger.data.revision, quotes: legacy.data ?? quotes.data?.quotes ?? {}, totals: {}, fees: {}, marks: {}, issues: [] }
    : quotes.data?.revision === ledger.data?.revision ? quotes.data : null;
  const strategy = useApiResource<PositionsResponse>(showManual ? "/api/v1/position-watch" : null, refreshKey);
  const [selected, setSelected] = useState("");
  const [original, setOriginal] = useState<Entry>();
  const [historyId, setHistoryId] = useState<number>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const book = ledger.data;
  const signals = new Map(strategy.data?.items.map(item => [item.symbol, item]));
  function saved() {
    setNotice(original ? original.symbol+" 流水 #"+original.id+" 已修改，持仓和盈亏已重新计算" : "");
    setOriginal(undefined); setHistoryId(undefined);
    setSelected(""); setError(""); setVersion(n => n + 1);
  }
  async function undo(row: Entry, revision: number) {
    if (!window.confirm("撤销 " + row.symbol + " 在 " + row.day + " 的" + kinds[row.kind] + "记录？持仓和盈亏将重新计算。")) return;
    setBusy(true);
    try {
      await submitLocal("holdings", { kind: "undo", symbol: row.symbol, entry_id: row.id, revision });
      saved();
    } catch (err) {
      setError((err as Error).message);
    } finally { setBusy(false); }
  }
  const choices = book?.choices ?? [];
  const inspected = book?.history.find(r=>r.id===historyId);
  const available = new Set(choices.map(a => a.symbol));
  const balancesBySymbol = new Map(book?.balances.map(p => [p.symbol, p]));
  const selectedBalance = balancesBySymbol.get(selected);
  const sellOnly = selectedBalance?.listed && !selectedBalance.eligible && selectedBalance.quantity > 0;
  const held = book?.balances.some(p => p.quantity > 0);
  function edit(symbol: string) {
    if (!available.has(symbol) && balancesBySymbol.get(symbol)?.listed) {
      return <button className="text-command" onClick={() => setSelected(symbol)}>记卖出</button>;
    }
    return available.has(symbol) ? <button className="text-command" onClick={() => setSelected(symbol)}>
      {held ? "记交易" : "录入"}</button> : <a href="/settings">重新添加</a>;
  }
  return <main className="main-content ledger">
    <div className="page-title-row">
      <h1>真实持仓</h1>
      {book?.account_books && <a href="/wealth">财富总览</a>}
      {book?.account_books && <div className="segmented-control" role="group" aria-label="账本来源">
        <button className={view === "positions" ? "active" : ""} aria-pressed={view === "positions"} onClick={() => setView("positions")}>券商合并</button>
        <button className={view === "funds" ? "active" : ""} aria-pressed={view === "funds"} onClick={() => setView("funds")}>资金与负债</button>
        <button className={manual ? "active" : ""} aria-pressed={manual} onClick={() => setView("manual")}>手工账本</button>
      </div>}
      {showManual && <button className="primary-button" disabled={!choices.length} onClick={() => setSelected(choices[0].symbol)}>
        <Plus size={16}/>录入持仓</button>}
    </div>
    {ledger.loading ? <LoadingBlock/> : !book ? <ErrorBlock message={ledger.error ?? "无法读取持仓"} onRetry={onRetry}/> :
      accounts ? <AccountPortfolio refreshKey={refreshKey} onRetry={onRetry} choices={book.choices} funds={view === "funds"}/> : <>
      <p className="ledger-note">手动记账，按收盘价估值。<a href="/">查看策略持仓</a> · <a href="/research/cards">真实持仓复盘卡</a></p>
      {book.sandbox_imports && <ImportLab/>}
      {!outdated && <p className="ledger-note">累计总盈亏 = 浮动盈亏 + 已实现毛盈亏 − 累计佣金及费用。均价和摊薄成本价不计单列费用。汇总含已清仓记录。</p>}
      {book.history.some(r => !r.cancelled && r.kind === "opening" && !r.fee) &&
        <p className="ledger-note">若旧期初均价已含费用，仍沿用原价，未单列的费用不会再次扣除。</p>}
      {valuation?.issues.map(issue => <p key={issue} role="alert">{issue}</p>)}
      {quotes.data && !valuation && !quotes.loading && <ErrorBlock message="持仓流水已变化，请刷新估值" onRetry={onRetry}/>}
      {outdated && <p role="alert">当前后端版本较旧，成本和已实现盈亏仍含费用。请重启后端后再录入。</p>}
      {(oldServer ? legacy.error : quotes.error) && <ErrorBlock message={"行情暂不可用 · " + (oldServer ? legacy.error : quotes.error)} onRetry={onRetry}/>}
      {strategy.error && <ErrorBlock message={"策略暂不可用 · " + strategy.error} onRetry={onRetry}/>}
      {["USD", "CNY", "XXX"].map(currency => {
        const balances = book.balances.filter(p => p.currency === currency);
        return balances.length ? <CurrencyGroup key={currency} balances={balances} signals={signals}
          valuation={valuation} pricing={quotes.loading || legacy.loading} loading={strategy.loading} edit={edit}/> : null;
      })}
      {!held && <section className="workspace-section">
        <SectionHeader title="从观察列表录入" subtitle="当前没有未平仓记录">
          <a href="/settings">管理观察列表</a>
        </SectionHeader>
        <Records headers={["标的", "名称", "币种", "策略持仓", "操作"]} empty="暂无可录入的标的，请核对观察列表和资产资格"
          rows={choices.map(a => [a.symbol, a.name, a.currency, strategy.loading ? "计算中…" : reference(signals.get(a.symbol)), edit(a.symbol)])}/>
      </section>}
      {!!book.history.length && <Intraday key={book.revision} revision={book.revision}/> }
      {!!book.history.length && <section className="workspace-section">
        <SectionHeader title="持仓流水" subtitle="修改后按原顺序重算 · 仅最后一笔有效记录可撤销"/>
        {notice && <p className="ledger-note" role="status">{notice}</p>}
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
          rows={book.history.map(row => {
            const balance = balancesBySymbol.get(row.symbol);
            return [<>{row.symbol}<small>{balance?.currency ?? choices.find(a => a.symbol === row.symbol)?.currency}</small></>,
              row.day, kinds[row.kind], decimal(row.quantity), decimal(row.price, 2),
              decimal(row.fee, 2), row.realized == null || !balance ? "—" : gain(row.realized, balance.currency),
              <div className="holding-actions">
                {row.cancelled ? "已撤销" : row.editable && balance ?
                  <button className="text-command" disabled={busy} aria-label={"修改 "+row.symbol+" 流水 "+row.id}
                    onClick={()=>{setOriginal(row);setNotice("");}}>修改</button> : "已记录"}
                {!row.cancelled && balance?.last_id === row.id && balance.listed &&
                  <button className="text-command" disabled={busy} onClick={() => undo(row, book.revision)}>撤销</button>}
                {!!row.edits?.length && <button className="text-command" aria-expanded={historyId===row.id}
                  onClick={()=>setHistoryId(historyId===row.id ? undefined : row.id)}>历史 ({row.edits.length})</button>}
              </div>];
          })}/>
      </section>}
      {(available.has(selected) || sellOnly) && <EntryDialog key={selected} book={book} initial={selected} close={() => setSelected("")} saved={saved}/>}
      {original && balancesBySymbol.has(original.symbol) && <EntryDialog key={original.id} book={book}
        initial={original.symbol} original={original} close={()=>setOriginal(undefined)} saved={saved}/>}
    </>}
  </main>;
}
