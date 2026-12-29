import { useEffect, useRef, useState, type FormEvent } from "react";
import { Plus, X } from "lucide-react";
import { postLocal, submitLocal, useApiResource } from "../api";
import { Metrics, Records } from "../components/Records";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader, ToneValue } from "../components/Shared";
import { localToday, signedTone } from "../format";
import { label, type Account } from "./AccountEditor";

const actions = {
  opening: "期初余额", deposit: "入金", withdrawal: "出金", transfer: "内部转账", fx: "换汇",
  borrow: "借款", repay: "偿还本金", dividend: "现金分红", fee: "费用", check: "对账快照",
};
const descriptions = { ...actions, buy: "证券买入", sell: "证券卖出" };
type Kind = keyof typeof actions;
type Balance = { currency: string; cash: string; debt: string; external: string };
type Pocket = Balance & { account_id: string; since: string };
type Source = { id: number; account_id: string; day: string; kind: keyof typeof descriptions;
  currency: string; amount: string; external_id: string; peer?: string; target_currency?: string;
  received?: string; debt?: string; undone_at?: string };
type Leg = Source & { cash: string; debt: string; debt_change: string; cash_gap?: string; debt_gap?: string;
  actual_cash?: string; actual_debt?: string; symbol?: string; source_line?: number; rate?: string; pair?: string };
type Report = { balances: Pocket[]; totals: Balance[]; history: Leg[]; cancelled: Source[]; pending: Leg[];
  currencies: string[]; revision: string; latest: Source | null };
type Preview = { token: string; impacts: Leg[]; balances: Pocket[] };
const path = "accounts/funds";
const nameOf = (accounts: Account[], id: string) => {
  const account = accounts.find(a => a.account === id);
  return account ? label(account) : "账户待核对";
};
function amount(value: string) {
  const [whole, fraction = ""] = value.split(".");
  if (/e/i.test(value)) return value;
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + "." + fraction.replace(/0+$/, "").padEnd(2, "0");
}
function gap(row: Leg) {
  if (row.rate) return <small>{row.pair} · {Number(row.rate).toLocaleString("en-US", { maximumSignificantDigits: 9 })}</small>;
  if (row.cash_gap == null || row.debt_gap == null) return null;
  const matched = !Number(row.cash_gap) && !Number(row.debt_gap);
  return <span className={matched ? "" : "fund-warning"}>{matched ? "相符" :
    "现金差 " + amount(row.cash_gap) + " · 负债差 " + amount(row.debt_gap)}
    <small>快照 {amount(row.actual_cash!)} / {amount(row.actual_debt!)}</small></span>;
}

type AssetLine = {
  currency: string; assets: string | null; market_value: string | null;
  holding_pnl: string | null; cash: string | null; missing: string[]; quote_days: string[];
};
type AssetReport = {
  revision: string;
  items: (AssetLine & { account_id: string })[];
  totals: (AssetLine & { accounts: number })[];
};

function AssetMetrics({ line, title, combined = false }: {
  line: AssetLine; title: string; combined?: boolean;
}) {
  const money = (n: string | null) => n === null ? "—" : amount(n);
  const { currency, cash, holding_pnl: pnl, quote_days: days } = line;
  const cashLabel = cash === null || cash === "0.00" ? "现金" : cash.startsWith("-") ? "现金 · 融资借贷" : "现金 · 余额";
  return <section className={combined ? "fund-combined" : undefined}>
    <SectionHeader title={title} subtitle={days.length ? "本地收盘价 · " + days.join(" / ") : undefined}/>
    <Metrics items={{
      总资产: money(line.assets),
      持仓市值: money(line.market_value),
      持仓总盈亏: pnl === null ? "—" : <ToneValue tone={signedTone(Number(pnl))}>{money(pnl)}</ToneValue>,
      [cashLabel]: <span className={cash?.startsWith("-") ? "fund-warning" : undefined}>{money(cash)}</span>,
    }}/>
    {cash === null && currency !== "XXX" && <p className="ledger-note">{combined
      ? "部分账户缺少 " + currency + " 期初现金，暂不汇总现金与总资产。"
      : "请登记 " + currency + " 期初现金，补齐后显示总资产。"}</p>}
    {!!line.missing.length && <p className="fund-warning">{line.missing.join("、")} 缺少有效的本地收盘价或币种信息，暂无法汇总持仓。</p>}
  </section>;
}

function AccountAssets({ accounts, revision, refreshKey, onRetry, combined }: {
  combined: boolean;
  accounts: Account[]; revision: string; refreshKey: number; onRetry: () => void;
}) {
  const { data, error, loading } = useApiResource<AssetReport>("/api/v1/accounts/funds/assets", refreshKey);
  if (loading) return <LoadingBlock rows={2}/>;
  if (!data || data.revision !== revision)
    return <ErrorBlock message={error ?? "账本已变化，请刷新账户资产"} onRetry={onRetry}/>;
  return <div className="fund-assets">
    {combined && data.totals.map(line => <AssetMetrics key={line.currency} combined line={line}
      title={"所有账户合计 · " + line.currency + "（" + line.accounts + " 户）"}/>)}
    {combined && data.items.some(line => line.currency === "XXX") &&
      <p className="fund-warning">币种待核对的持仓未计入汇总。</p>}
    {combined && data.totals.length > 0 && <h3 className="fund-detail-title">分户明细</h3>}
    {accounts.map(account => {
      const lines = data.items.filter(i => i.account_id === account.account);
      if (!lines.length) return <p key={account.account} className="ledger-note">{label(account)} · 暂无持仓或资金期初</p>;
      return lines.map(line => <AssetMetrics key={account.account + line.currency} line={line}
        title={label(account) + " · " + (line.currency === "XXX" ? "币种待核对" : line.currency)}/>);
    })}
  </div>;
}

function FundDialog({ accounts, report, initial, close, saved }: {
  accounts: Account[]; report: Report; initial: string; close: () => void; saved: (msg: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [owner, setOwner] = useState(initial || (accounts.length === 1 ? accounts[0].account : ""));
  const [kind, setKind] = useState<Kind>(report.balances.some(b => b.account_id === owner && b.currency === "USD") ? "deposit" : "opening");
  const [separate, setSeparate] = useState(false);
  const signedOpening = kind === "opening" && !separate;
  const [currency, setCurrency] = useState("USD");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [ref] = useState(() => "cash-" + crypto.randomUUID());
  const snapshot = kind === "opening" || kind === "check";
  const pocket = report.balances.find(b => b.account_id === owner && b.currency === currency);
  const name = (id: string) => nameOf(accounts, id);
  useEffect(() => { dialog.current?.showModal(); }, []);
  useEffect(() => {
    dialog.current?.scrollTo(0, 0);
    if (preview) dialog.current?.querySelector("h2")?.focus();
  }, [preview]);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const fields = Object.fromEntries(new FormData(e.currentTarget));
    if (!preview && signedOpening) {
      const cash = String(fields.amount).trim();
      if (!/^-?\d{1,12}(?:\.\d{1,6})?$/.test(cash)) return setError("现金请填写最多 12 位整数和 6 位小数，融资用负数。");
      fields.amount = cash.startsWith("-") ? "0" : cash;
      fields.debt = cash.startsWith("-") ? cash.slice(1) : "0";
    }
    setBusy(true);
    setError("");
    try {
      if (preview) {
        await submitLocal(path + "/confirm", { token: preview.token });
        saved(name(owner) + " · 已登记" + actions[kind]);
      } else {
        setPreview(await postLocal<Preview>(path + "/preview", fields));
      }
    } catch (err) {
      setPreview(null);
      setError(err instanceof TypeError ? "网络异常，请先刷新核对资金记录" : (err as Error).message);
    } finally { setBusy(false); }
  }
  return <dialog ref={dialog} className="watch-editor ledger-editor account-editor" aria-labelledby="fund-title"
    onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
    <form onSubmit={submit}>
      <header><h2 id="fund-title" tabIndex={-1}>{preview ? "核对" + actions[kind] : "登记资金"}</h2>
        <button className="icon-button" type="button" aria-label="关闭" disabled={busy} onClick={close}><X size={18}/></button>
      </header>
      <fieldset className="account-fields" hidden={!!preview} disabled={!!preview || busy} onChange={() => setError("")}>
        <label>券商账户<select name="account_id" required value={owner} onChange={e => setOwner(e.target.value)}>
          <option value="" disabled>选择账户</option>
          {accounts.map(a => <option key={a.account} value={a.account}>{label(a)}</option>)}
        </select></label>
        <div className="entry-fields">
          <label>类型<select name="kind" value={kind} onChange={e => setKind(e.target.value as Kind)}>
            {Object.entries(actions).map(([key, title]) => <option key={key} value={key}
              disabled={key === "transfer" && accounts.length < 2}>{title}</option>)}
          </select></label>
          <label>日期<input type="date" name="day" required max={localToday()} defaultValue={localToday()}/></label>
        </div>
        <div className="entry-fields">
          <label>{kind === "fx" ? "卖出币种" : "币种"}<select name="currency" value={currency} onChange={e => setCurrency(e.target.value)}>
            {report.currencies.map(c => <option key={c}>{c}</option>)}
          </select></label>
          {signedOpening ? <label>期初现金<input key={owner + currency} name="amount" type="text" required
            maxLength={20} placeholder="正数为余额，负数为融资"/></label> :
            <label>{snapshot ? "现金余额" : kind === "fx" ? "实际付出" : "金额"}
              <input key={owner + kind + currency} name="amount" type="number" required min={snapshot ? 0 : 0.000001} step="0.000001" max="999999999999.999999"/></label>}
        </div>
        {kind === "opening" && <label className="fund-separate"><input type="checkbox" checked={separate}
          onChange={e => setSeparate(e.target.checked)}/>分别登记现金和负债</label>}
        {snapshot && !signedOpening && <label>负债余额<input key={owner + kind + currency} type="number" name="debt" min="0" step="0.000001" required placeholder="无负债请填 0"/></label>}
        {kind === "transfer" && <label>转入账户<select key={owner} name="peer" required defaultValue="">
          <option value="" disabled>选择同币种转入账户</option>
          {accounts.filter(a => a.account !== owner).map(a => <option key={a.account} value={a.account}>{label(a)}</option>)}
        </select></label>}
        {kind === "fx" && <div className="entry-fields" key={owner + currency}>
          <label>买入币种<select name="target_currency" required defaultValue="">
            <option value="" disabled>请选择</option>
            {report.currencies.filter(c => c !== currency).map(c => <option key={c}>{c}</option>)}
          </select></label>
          <label>实际到账<input type="number" name="received" min="0.000001" step="0.000001" required/></label>
        </div>}
        <label>来源编号<input name="external_id" required maxLength={64} pattern="[A-Za-z0-9_.\-]+" defaultValue={ref}/></label>
        <small className="ledger-note">{kind === "opening" ? "按当日开始前余额登记。使用单项现金时融资填负数，勿重复登记借款。当天及之后的成交自动计入。" :
          kind === "check" ? "按当日结束时的账单登记。差额为账单减账本，不改余额。" :
          "使用实际发生额。证券成交及其费用自动计入，请勿重复登记。"}
          {owner && (pocket ? " 当前现金 " + amount(pocket.cash) + "，负债 " + amount(pocket.debt) : " 该户币种尚无期初。")}</small>
      </fieldset>
      {preview && <>
        <p className="ledger-note">{preview.impacts[0].day} · {preview.impacts[0].external_id}</p>
        {preview.balances.map(b => {
          const leg = preview.impacts.find(r => r.currency === b.currency && r.account_id === b.account_id)!;
          return <div className="fund-preview" key={b.account_id + b.currency}>
            <strong>{name(b.account_id)} · {b.currency}</strong>
            {gap(leg)}
            {kind !== "check" && <span>现金变动 {amount(leg.amount)} · 负债变动 {amount(leg.debt_change)}</span>}
            <span>预计当前现金 {amount(b.cash)} · 负债 {amount(b.debt)}</span>
            {Number(b.cash) < 0 && <span className="fund-warning">现金余额为负，请核对资金来源。</span>}
          </div>;
        })}
      </>}
      {error && <div role="alert">{error}</div>}
      <footer>{preview ? <button type="button" className="text-command" disabled={busy} onClick={() => setPreview(null)}>返回修改</button> :
        <span className="ledger-note">仅本地记账，不划转资金</span>}
        <button className="primary-button" disabled={busy}>{busy ? "处理中…" : preview ? "确认登记" : "预览变动"}</button>
      </footer>
    </form>
  </dialog>;
}

export default function FundsPanel({ accounts, refreshKey, onRetry }: {
  accounts: Account[]; refreshKey: number; onRetry: () => void;
}) {
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("");
  const [notice, setNotice] = useState("");
  const [problem, setProblem] = useState("");
  const { data, loading, error } = useApiResource<Report>("/api/v1/" + path, version + refreshKey);
  if (loading) return <LoadingBlock/>;
  if (!data) return <ErrorBlock message={error ?? "资金账本暂不可用"} onRetry={onRetry}/>;
  if (!accounts.length) return <EmptyState title="尚未登记账户" detail="请先在「券商合并」登记账户，再填入各币种期初。"/>;
  const name = (id: string) => nameOf(accounts, id);
  const latest = data.latest;
  const visible = (r: Source | Pocket) => !filter || r.account_id === filter;
  const balances = data.balances.filter(visible);
  const pending = data.pending.filter(visible);
  const cancelled = data.cancelled.filter(r => visible(r) || r.peer === filter);
  const selected = accounts.filter(a => !filter || a.account === filter);
  const rows = data.history.filter(visible);
  function saved(msg: string) {
    setEditing(false); setProblem(""); setNotice(msg); setVersion(v => v + 1);
  }
  async function undo(entry: Source, revision: string) {
    const destination = entry.peer ? " → " + name(entry.peer) : entry.received ? " → " + entry.received + " " + entry.target_currency : "";
    if (!window.confirm("撤销 " + name(entry.account_id) + " " + entry.day + " 的" + descriptions[entry.kind] +
      " " + entry.amount + " " + entry.currency + destination + "？\n来源编号 " + entry.external_id + "。关联余额将一起重算。")) return;
    setBusy(true);
    try {
      saved(await submitLocal(path + "/undo", { id: entry.id, revision }));
    } catch (err) { setProblem((err as Error).message); } finally { setBusy(false); }
  }
  return <div className="fund-panel">
    <div className="account-actions">
      <button className="primary-button" disabled={busy} onClick={() => setEditing(true)}><Plus size={16}/>登记资金</button>
      {latest && (visible(latest) || latest.peer === filter) && <button className="text-command"
        disabled={busy} onClick={() => undo(latest, data.revision)}>撤销最近一笔资金记录</button>}
    </div>
    {editing && <FundDialog accounts={accounts} report={data} initial={filter} saved={saved} close={() => setEditing(false)}/>}
    {notice && <p role="status" className="account-success">{notice}</p>}
    {problem && <ErrorBlock message={problem} onRetry={onRetry}/>}
    <SectionHeader title="账户资产">
      <select value={filter} aria-label="筛选资金账户" onChange={e => setFilter(e.target.value)}>
        <option value="">全部账户</option>
        {accounts.map(a => <option key={a.account} value={a.account}>{label(a)}</option>)}
      </select>
    </SectionHeader>
    <p className="ledger-note">总资产 = 持仓市值 + 现金。现金已扣除未偿本金，正数为余额，负数为融资借贷。持仓总盈亏仅计仍持有的周期，已扣交易费用。</p>
    <AccountAssets combined={!filter} accounts={selected} revision={data.revision} refreshKey={version + refreshKey} onRetry={onRetry}/>
    <details className="fund-section">
      <summary>现金与负债明细</summary>
      {!filter && <Records headers={["币种", "账面现金合计", "未偿负债合计", "累计外部净流入"]}
        empty="暂无已登记余额" rows={data.totals} renderRow={t =>
          [t.currency, amount(t.cash), amount(t.debt), amount(t.external)]}/>}
      <Records headers={["账户", "币种", "期初日", "账面现金", "未偿负债", "外部净流入"]} rows={balances} renderRow={b =>
        [name(b.account_id), b.currency, b.since, amount(b.cash), amount(b.debt), amount(b.external)]}/>
    </details>
    {!!pending.length && <section className="fund-section">
      <SectionHeader title="未计入余额的成交" subtitle="缺期初、币种待核对或早于期初"/>
      <Records headers={["账户", "日期", "币种", "标的", "净额", "来源编号"]}
        rows={pending} renderRow={r => [name(r.account_id), r.day, r.currency, r.symbol, amount(r.amount), r.external_id]}/>
    </section>}
    <section className="fund-section">
      <SectionHeader title="资金流水" subtitle="对账差额为当日快照减账本"/>
      <Records key={filter} headers={["日期", "账户 / 币种", "类型", "现金变动", "负债变动", "余额 / 负债", "来源编号"]}
        rows={rows} renderRow={r => [r.day, <>{name(r.account_id)}<small>{r.currency}</small></>,
          <>{descriptions[r.kind]}<small>{r.symbol ?? (r.peer ? name(r.peer) : null)}</small>{gap(r)}</>,
          amount(r.amount), amount(r.debt_change), <>{amount(r.cash)}<small>{amount(r.debt)}</small></>,
          <>{r.external_id}{r.source_line && <small>持仓第 {r.source_line} 行</small>}</>]}/>
    </section>
    {!!cancelled.length && <details className="fund-section"><summary>已撤销资金记录（{cancelled.length}）</summary>
      <Records headers={["日期", "账户", "类型", "金额", "来源编号", "撤销时间 UTC"]}
        rows={cancelled} renderRow={r => [r.day, name(r.account_id), descriptions[r.kind], r.amount + " " + r.currency,
          r.external_id, r.undone_at]}/>
    </details>}
  </div>;
}
