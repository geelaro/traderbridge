import { useState } from "react";
import { ChevronDown, FileUp, Plus, Search } from "lucide-react";
import { useApiResource } from "../api";
import { Records } from "../components/Records";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader, ToneValue } from "../components/Shared";
import { signedTone } from "../format";
import { decimal, accountKinds as kinds, type AccountKind as Kind, type Book } from "./book";
import { AssignHolding } from "./AssignHolding";
import { FundsPanel } from "./FundsPanel";
import { AccountEditor, label, type Account, type Action, type Balance } from "./AccountEditor";

type Flow = { day: string; kind: Kind; external_id: string; source_line: number; cancelled: number;
  price: string; fee: string; quantity: string; realized: string | null };
type Portfolio = { assigned:Record<string,string>; accounts: (Account & { entries?: Flow[]; cancelled_symbols: string[] })[]; balances: Balance[]; assets: Record<string, Book["choices"][number]> };
const endpoint = "/api/v1/accounts";

function Amounts({ row }: { row: Balance }) {
  const qty = Number(row.quantity);
  const cost = Number(row.basis);
  const pnl = Number(row.realized);
  return <>
    <span data-title="数量">{decimal(qty)}</span>
    <span data-title="平均成本">{qty ? decimal(cost / qty, 2) : "—"}</span>
    <span data-title="持仓成本">{decimal(cost, 2)}</span>
    <span data-title="已实现盈亏"><ToneValue tone={signedTone(pnl)}>{decimal(pnl, 2)}</ToneValue></span>
  </>;
}

function Flows({ symbol, account, onRetry, cancelledOnly = false }: {
  symbol: string; account: Account; onRetry: () => void; cancelledOnly?: boolean;
}) {
  const [retry, setRetry] = useState(0);
  const { loading, data, error } = useApiResource<Portfolio>(endpoint + "?symbol=" + encodeURIComponent(symbol), retry);
  if (loading) return <LoadingBlock rows={2}/>;
  if (!data) return <ErrorBlock message={error ?? "流水读取失败"} onRetry={() => setRetry(v => v + 1)}/>;
  const latest = data.accounts.find(a => a.account === account.account);
  if (latest?.revision !== account.revision) {
    return <ErrorBlock message="账户流水已变化，请刷新持仓后重新查看" onRetry={onRetry}/>;
  }
  return <div className="book-flows">
    <h3>{label(account)} · {symbol} 流水</h3>
    <Records headers={["日期", "类型", "数量", "单价", "费用", "已实现盈亏", "来源编号", "状态"]}
      rows={(latest.entries ?? []).filter(e => !cancelledOnly || e.cancelled).reverse().map(e => [
        e.day, kinds[e.kind], e.kind === "split" ? "× " + e.quantity : decimal(Number(e.quantity)),
        e.kind === "split" ? "—" : decimal(Number(e.price), 2),
        e.kind === "opening" && !Number(e.fee) ? "已含" : decimal(Number(e.fee), 2),
        e.realized === null || e.cancelled ? "—" : decimal(Number(e.realized), 2),
        <>{e.external_id}<small>第 {e.source_line} 行</small></>, e.cancelled ? "已撤销" : "有效",
      ])}/>
  </div>;
}

function Holding({ row, data, accounts, onRetry }: {
  row: Balance; data: Portfolio; accounts: Account[]; onRetry: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState("");
  const asset = data.assets[row.symbol];
  const parts = accounts.flatMap(account => {
    const balance = account.balances.find(b => b.symbol === row.symbol);
    return balance ? [{ account, balance }] : [];
  });
  const currency = asset?.currency && asset.currency !== "XXX" ? asset.currency : "币种待核对";
  return <div className="book-holding">
    <button className="book-grid book-summary" aria-expanded={open} onClick={() => setOpen(!open)}>
      <span className="book-name"><strong>{row.symbol}</strong>
        <small>{asset?.name !== row.symbol && asset?.name ? asset.name + " · " : ""}{currency}</small>
      </span>
      <Amounts row={row}/>
      <span className="book-trigger">{parts.length} 户明细 <ChevronDown size={16} aria-hidden/></span>
    </button>
    {open && <div className="book-parts">
      {parts.map(({ account, balance }) => <div key={account.account}>
        <div className="book-grid book-account">
          <span className="book-name">{label(account)}{!Number(balance.quantity) && <small>已清仓</small>}</span>
          <Amounts row={balance}/>
          <button className="text-command book-trigger" aria-expanded={source === account.account}
            aria-label={label(account) + " " + row.symbol + " 流水"}
            onClick={() => setSource(source === account.account ? "" : account.account)}>
            {source === account.account ? "收起流水" : "查看流水"}
          </button>
        </div>
        {source === account.account && <Flows account={account} symbol={row.symbol} onRetry={onRetry}/>}
      </div>)}
    </div>}
  </div>;
}

export function AccountPortfolio({ refreshKey, onRetry, choices, funds, original, analysis }: {
  refreshKey: number; onRetry: () => void; choices: Book["choices"]; funds: boolean; original:Book["balances"]; analysis:(account:Account)=>React.ReactNode;
}) {
  const [version, setVersion] = useState(0);
  const [action, setAction] = useState<Action | null>(null);
  const [message, setMessage] = useState("");
  const { data, loading, error } = useApiResource<Portfolio>(endpoint, refreshKey + version);
  const [filter, setFilter] = useState("");
  const [search, setSearch] = useState("");
  const [history, setHistory] = useState("");
  const [closed, setClosed] = useState(false);
  if (loading) return <LoadingBlock/>;
  if (!data) return <ErrorBlock message={error ?? "无法读取分户账本"} onRetry={onRetry}/>;
  if (funds) return <FundsPanel accounts={data.accounts} refreshKey={refreshKey} onRetry={onRetry}/>;
  function saved(note: string, newId?: string, enter = false) {
    if (newId) {
      setFilter(newId);
      setHistory("");
    }
    setAction(enter ? "manual" : null);
    setMessage(note);
    setSearch("");
    setVersion(n => n + 1);
  }
  const pending = original.filter(b=>!Object.hasOwn(data.assigned,b.symbol));
  const accounts = data.accounts.filter(a => !filter || filter === a.account);
  const balances = filter ? accounts[0]?.balances ?? [] : data.balances;
  const empty = accounts.filter(a => !a.balances.length);
  const cancelled = accounts.flatMap(account => account.cancelled_symbols.map(symbol => ({
    account, symbol, key: account.account + ":" + symbol,
  })));
  const selected = cancelled.find(item => item.key === history);
  const rows = balances.filter(row => (closed || Number(row.quantity) > 0) &&
    (row.symbol + " " + data.assets[row.symbol]?.name).toUpperCase().includes(search.trim().toUpperCase()));
  return <section className="book-portfolio">
    <div className="account-actions">
      <button className={data.accounts.length ? "secondary-button" : "primary-button"} onClick={() => setAction("register")}>手动添加券商账户</button>
      {!!data.accounts.length && <>
        <button className="primary-button" onClick={() => setAction("manual")}><Plus size={16}/>录入持仓</button>
        <button className="secondary-button" onClick={() => setAction("csv")}><FileUp size={16}/>导入 CSV</button>
        {accounts.some(a => a.last_batch) && <button className="text-command" onClick={() => setAction("undo")}>撤销最近一批</button>}
      </>}
    </div>
    {action && <AccountEditor key={action} action={action} accounts={data.accounts} initial={filter}
      choices={action==="register" && pending.length ? [] : choices} assets={data.assets} close={() => setAction(null)} saved={saved}/>}
    {message && <p role="status" className="account-success">{message}</p>}
    {!!pending.length && <AssignHolding key={pending.map(p=>p.symbol).join(",")} pending={pending} accounts={data.accounts} saved={saved}/>}
    {!data.accounts.length ? <EmptyState title="尚未登记券商账户" detail="无需连接券商。登记账户后，可手动录入观察列表中的标的或导入 CSV。"/> : <>
    <p className="ledger-note">按原币汇总已归户持仓。成本含买入费用，已实现盈亏已扣费用。选择账户可查看周期分析和复盘。</p>
    <div className="book-tools">
      <select aria-label="筛选券商账户" value={filter} onChange={e => { setFilter(e.target.value); setHistory(""); }}>
        <option value="">全部账户（{data.accounts.length}）</option>
        {data.accounts.map(a => <option key={a.account} value={a.account}>{label(a)}</option>)}
      </select>
      <label><Search size={16} aria-hidden/><input type="search" aria-label="搜索代码或名称"
        placeholder="搜索代码或名称" value={search} onChange={e => setSearch(e.target.value)}/></label>
      <label><input type="checkbox" checked={closed} onChange={e => setClosed(e.target.checked)}/>含已清仓</label>
      {!!cancelled.length && <>
        <select className={selected ? "book-history-open" : undefined}
          aria-label="已撤销流水" value={selected?.key ?? ""} onChange={e => setHistory(e.target.value)}>
          <option value="">查看已撤销流水</option>
          {cancelled.map(({ key, account, symbol }) =>
            <option key={key} value={key}>{label(account)} · {symbol}（已撤销）</option>)}
        </select>
        {selected && <button className="text-command" onClick={() => setHistory("")}>收起流水</button>}
      </>}
    </div>
    {selected && <Flows key={selected.key + ":" + selected.account.revision} account={selected.account}
      symbol={selected.symbol} onRetry={onRetry} cancelledOnly/>}
    {filter && accounts[0] && <>
      <a href={"/research/cards?account="+filter}>查看 {label(accounts[0])} 的持仓复盘</a>
      {accounts[0].balances.some(b=>Number(b.quantity)>0) && analysis(accounts[0])}
    </>}
    {!!empty.length && <p className="ledger-note">{empty.map(label).join("、")} 暂无有效流水，汇总仅覆盖已录入部分。</p>}
    <SectionHeader title={filter ? "账户持仓" : "合并持仓"} subtitle={rows.length + " 个标的"}/>
    {!rows.length ? <EmptyState title={search ? "没有匹配的标的" : "暂无持仓"}
      detail={balances.length && !closed ? "可勾选「含已清仓」查看历史记录。" : undefined}/> : <>
      <div className="book-grid book-head" aria-hidden="true">
        <span>标的 / 币种</span><span>数量</span><span>平均成本</span><span>持仓成本</span><span>已实现盈亏</span><span>券商账户</span>
      </div>
      {rows.map(row => <Holding key={filter + ":" + row.symbol} row={row} accounts={accounts} data={data} onRetry={onRetry}/>)}
    </>}
    </>}
  </section>;
}
