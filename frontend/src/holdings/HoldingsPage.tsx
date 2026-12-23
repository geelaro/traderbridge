import { useState } from "react";
import { Plus } from "lucide-react";
import { useApiResource } from "../api";
import type { ViewProps } from "../components/AnalysisView";
import { Metrics, Records } from "../components/Records";
import { ErrorBlock, LoadingBlock, SectionHeader, ToneValue } from "../components/Shared";
import { percent, positionActionText, signedTone } from "../format";
import type { PositionItem, PositionsResponse } from "../types";
import { decimal, type Book } from "./book";
import { ImportLab } from "./ImportLab";
import { EntryDialog } from "./EntryDialog";
import { LedgerRows } from "./LedgerRows";
import { Intraday } from "./Intraday";
import type {Account} from "./AccountEditor";
import { AccountPortfolio } from "./AccountPortfolio";

type Totals = {
  basis:string;fees:string;realized:string;value:string|null;floating:string|null;cumulative:string|null;
};
type Cycle = Totals & {
  symbol:string;currency:string;quantity:string;opened:string;entry_ids:number[];sales:[number,string][];
  adjusted:string;average:string;breakeven:string;quote:{day:string;close:number}|null;
};
type Current = {revision:number;cycles:Cycle[];totals:Record<string,Totals>};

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

function CurrencyGroup({positions, totals, names, signals, loading, edit, account}: {
  positions: Cycle[]; totals?: Totals; names: Map<string,string>;
  signals: Map<string, PositionItem>; loading:boolean; account?:string; edit?:(symbol:string)=>React.ReactNode;
}) {
  const currency=positions[0].currency;
  const amount=(n?:string|null)=>exactMoney(n,currency);
  const profit=(n?:string|null)=>cumulative(n,currency);
  const missing=positions.filter(p=>!p.quote).length;
  return <section className="workspace-section">
    <SectionHeader title={currency === "CNY" ? "人民币 · CNY" : currency === "USD" ? "美元 · USD" : "币种待核对"} subtitle={positions.length + " 项持仓"} />
    {totals && <Metrics items={{
      累计盈亏: profit(totals.cumulative), 持仓市值: amount(totals.value), 持仓成本: amount(totals.basis),
      浮动盈亏: profit(totals.floating), 已实现毛盈亏: profit(totals.realized), 交易费用: amount(totals.fees),
    }}/>}
    {!!missing && <p className="ledger-note">{missing} 项缺少有效收盘价，暂不汇总市值、浮动盈亏和累计盈亏。</p>}
    <Records headers={["标的 / 数量", "摊薄成本", "收盘价", "市值 / 币种内占比", "累计盈亏", "策略持仓", "操作"]}
      rows={positions.map(p => [
        <>{p.symbol} · {decimal(Number(p.quantity))}<small>{names.get(p.symbol)}</small><small>建仓 {p.opened}</small></>,
        <><strong>{amount(p.adjusted)}</strong><small>均价 {amount(p.average)}</small>
          <small>保本 {amount(p.breakeven)}</small></>,
        <>{p.quote ? decimal(p.quote.close,2) : "—"}<small>{p.quote?.day}</small></>,
        <>{amount(p.value)}<small>{Number(totals?.value)>0 && p.value ? percent(Number(p.value)/Number(totals?.value)*100) : "—"}</small></>,
        <><strong>{profit(p.cumulative)}</strong>
          <small>浮动 {profit(p.floating)} {p.floating && Number(p.basis)>0 ? percent(Number(p.floating)/Number(p.basis)*100,2,true) : ""}</small>
          <small>已实现毛盈亏 {profit(p.realized)}</small><small>交易费用 {amount(p.fees)}</small></>,
        loading ? "计算中…" : reference(signals.get(p.symbol)),
        <div className="holding-actions">{edit?.(p.symbol)}
          <a href={"/research/cards?"+(account?"account="+account+"&":"")+"symbol="+encodeURIComponent(p.symbol)} aria-label={"复盘 "+p.symbol}>复盘</a>
        </div>,
      ])}/>
  </section>;
}

function AccountAnalysis({account,choices,onRetry,refreshKey}:{
  account:Account;choices:Book["choices"];onRetry:()=>void;refreshKey:number;
}) {
  const {data,loading,error}=useApiResource<Current>("/api/v1/accounts/"+account.account+"/current",refreshKey);
  const strategy=useApiResource<PositionsResponse>("/api/v1/position-watch", refreshKey);
  if(loading)return <LoadingBlock/>;
  if(!data || data.revision!==account.revision)return <ErrorBlock message={error??"流水已变化，请刷新"} onRetry={onRetry}/>;
  const names=new Map(choices.map(a=>[a.symbol,a.name]));
  const signals=new Map(strategy.data?.items.map(item=>[item.symbol,item]));
  return <>
    <p className="ledger-note">当前周期按成交价计算成本，费用单列，累计盈亏已扣费。</p>
    {["USD","CNY","XXX"].map(currency=>{
      const positions=data.cycles.filter(p=>p.currency===currency);
      return positions.length ? <CurrencyGroup key={currency} positions={positions} names={names} signals={signals}
        totals={data.totals[currency]} loading={strategy.loading}
        account={account.account}/> : null;
    })}
  </>;
}

export default function HoldingsPage({ refreshKey, onRetry }: ViewProps) {
  const [version, setVersion] = useState(0);
  const ledger = useApiResource<Book>("/api/v1/holdings", refreshKey + version);
  const [view, setView] = useState<"positions" | "funds">("positions");
  const accounts = !!ledger.data?.account_books;
  const showManual = !!ledger.data && !accounts;
  const report = useApiResource<Current>(showManual ? "/api/v1/holdings/current" : null, refreshKey + version);
  const current = report.data?.revision === ledger.data?.revision ? report.data : null;
  const positions = current?.cycles ?? [];
  const visible = new Set(positions.flatMap(p=>p.entry_ids));
  const sales = new Map(positions.flatMap(p=>p.sales));
  const rows = ledger.data?.history.filter(r=>visible.has(r.id)) ?? [];
  const names = new Map(ledger.data?.balances.map(p=>[p.symbol,p.name]));
  const strategy = useApiResource<PositionsResponse>(showManual ? "/api/v1/position-watch" : null, refreshKey);
  const [selected, setSelected] = useState("");
  const book = ledger.data;
  const signals = new Map(strategy.data?.items.map(item => [item.symbol, item]));
  const [notice,notify] = useState("");
  function saved(message="") {
    notify(message);
    setSelected(""); setVersion(n => n + 1);
  }
  const choices = book?.choices ?? [];
  const available = new Set(choices.map(a => a.symbol));
  const balancesBySymbol = new Map(book?.balances.map(p => [p.symbol, p]));
  const selectedBalance = balancesBySymbol.get(selected);
  const sellOnly = selectedBalance?.listed && !selectedBalance.eligible && selectedBalance.quantity > 0;
  const held = positions.length > 0;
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
      </div>}
      {showManual && <button className="primary-button" disabled={!choices.length} onClick={() => setSelected(choices[0].symbol)}>
        <Plus size={16}/>录入持仓</button>}
    </div>
    {ledger.loading ? <LoadingBlock/> : !book ? <ErrorBlock message={ledger.error ?? "无法读取持仓"} onRetry={onRetry}/> :
      accounts ? <AccountPortfolio refreshKey={refreshKey} onRetry={onRetry} choices={book.choices} funds={view === "funds"}
        original={book.balances} analysis={a=><AccountAnalysis key={a.account+":"+a.revision} account={a}
          choices={book.choices} onRetry={onRetry} refreshKey={refreshKey}/>}/> : <>
      <p className="ledger-note">手动记账，按收盘价估值。<a href="/">查看策略持仓</a> · <a href="/research/cards">真实持仓复盘卡</a></p>
      {!book.account_books && !book.sandbox_imports && <details className="ledger-note">
        <summary>如何手动添加多个券商账户？</summary>
        <p>分户账本支持手动登记券商和持仓，无需券商凭据。请用所有者账户登录。若尚未启用，请在本机设置
          <code> TRADERBRIDGE_OWNER_PASSWORD </code>和 <code>TRADERBRIDGE_ACCOUNTS_DB</code>，
          为后者指定独立的 .pios.db 文件绝对路径，重启 API 后进入「券商合并」。</p>
        <p>原持仓可逐个预览并归入券商账户，原始记录保留。</p>
      </details>}
      {book.sandbox_imports && <ImportLab/>}
      {notice && <p role="status" className="ledger-note">{notice}</p>}
      {report.loading ? <LoadingBlock/> : !current ?
        <ErrorBlock message={report.error ?? "持仓流水已变化，请刷新估值"} onRetry={onRetry}/> :
        held && <p className="ledger-note">仅统计当前持仓周期。累计盈亏 = 浮动盈亏 + 已实现毛盈亏 − 交易费用。</p>}
      {rows.some(r => r.kind === "opening" && !r.fee) &&
        <p className="ledger-note">若期初均价已含费用，未单列的费用不会再次扣除。</p>}
      {strategy.error && <ErrorBlock message={"策略暂不可用 · " + strategy.error} onRetry={onRetry}/>}
      {["USD", "CNY", "XXX"].map(currency => {
        const group = positions.filter(p => p.currency === currency);
        return group.length ? <CurrencyGroup key={currency} positions={group} names={names} signals={signals}
          totals={current?.totals[currency]} loading={strategy.loading} edit={edit}/> : null;
      })}
      {current && !held && <section className="workspace-section">
        <p className="ledger-note">当前没有持仓。<a href="/research/cards">查看历史复盘与流水</a></p>
        <SectionHeader title="从观察列表录入" subtitle="当前没有未平仓记录">
          <a href="/settings">管理观察列表</a>
        </SectionHeader>
        <Records headers={["标的", "名称", "币种", "策略持仓", "操作"]} empty="暂无可录入的标的，请核对观察列表和资产资格"
          rows={choices.map(a => [a.symbol, a.name, a.currency, strategy.loading ? "计算中…" : reference(signals.get(a.symbol)), edit(a.symbol)])}/>
      </section>}
      {held && <Intraday key={book.revision} revision={book.revision}/>}
      {!!rows.length && <section className="workspace-section">
        <SectionHeader title="持仓流水" subtitle="仅展示当前周期 · 修改后按原顺序重算"/>
        <LedgerRows book={book} rows={rows} sales={sales} saved={saved} onRetry={onRetry}/>
      </section>}
      {(available.has(selected) || sellOnly) && <EntryDialog key={selected} book={book} initial={selected} close={() => setSelected("")} saved={saved}/>}
    </>}
  </main>;
}
