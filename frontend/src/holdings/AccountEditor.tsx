import { useEffect, useRef, useState, type FormEvent } from "react";
import { X } from "lucide-react";
import { postLocal } from "../api";
import { Records } from "../components/Records";
import { localToday } from "../format";
import { decimal, accountKinds as kinds, type Book, type AccountKind as Kind } from "./book";

const brokers: Record<string, string> = { IBKR: "盈透", LONGPORT: "长桥", FUTU: "富途", SCHWAB: "嘉信", OTHER: "自定义券商" };
const titles = { register: "登记券商账户", manual: "录入持仓", csv: "导入 CSV", undo: "撤销最近一批" };
export type Action = keyof typeof titles;
export type Balance = { symbol: string; quantity: string; basis: string; realized: string };
export type Account = {
  account: string; alias: string; broker: string; revision: number; balances: Balance[];
  last_batch: string | null; last_import?: { size: number; created_at: string; symbols: string[] };
};
export const label = (a: Account) => (Object.hasOwn(brokers, a.broker) ? brokers[a.broker] : a.broker) + " · " + a.alias;
type Assets = { choices: Book["choices"]; assets: Record<string, Book["choices"][number]> };
type Preview = {
  token: string | null; errors: { line: number; reason: string }[]; balances: Balance[];
  rows: { line: number; external_id: string; day: string; kind: Kind; symbol: string;
    quantity: string; price: string; fee: string }[];
};

function ManualFields({ account, choices, assets }: Assets & { account: Account }) {
  const options = [...choices, ...account.balances.filter(b => Number(b.quantity) > 0)
    .map(b => assets[b.symbol]).filter(a => a?.listed && !a.eligible)];
  const [symbol, setSymbol] = useState("");
  const [kind, setKind] = useState<Kind>("opening");
  const [ref] = useState(() => "manual-" + crypto.randomUUID());
  const asset = options.find(a => a.symbol === symbol);
  const held = (s: string) => Number(account.balances.find(b => b.symbol === s)?.quantity ?? 0);
  const quantity = held(symbol);
  const opening = kind === "opening";
  const split = kind === "split";
  if (!options.length) return <p role="alert">暂无可录入标的，请先在设置中维护观察列表。</p>;
  return <>
    <label>观察列表<select required name="symbol" value={symbol} onChange={e => {
      const next = e.target.value;
      setSymbol(next);
      setKind(!options.find(a => a.symbol === next)?.eligible ? "sell" : held(next) ? "buy" : "opening");
    }}>
      <option value="" disabled>选择标的</option>
      {options.map(a => <option key={a.symbol} value={a.symbol}>{a.symbol} · {a.name} ({a.currency})</option>)}
    </select></label>
    {asset && <div className="account-fields" key={symbol}>
      <div className="account-kind">
        <div className="segmented-control" role="group" aria-label="流水类型">
          {(Object.keys(kinds) as Kind[]).filter(k => !asset.eligible ? k === "sell" :
            quantity ? k !== "opening" : k === "opening" || k === "buy").map(k =>
            <button type="button" key={k} aria-pressed={kind === k} className={kind === k ? "active" : ""}
              onClick={() => setKind(k)}>{kinds[k]}</button>)}
        </div>
        <span className="ledger-note">本户持有 {decimal(quantity)}</span>
      </div>
      <input type="hidden" name="kind" value={kind}/>
      <label>{opening ? "持仓日期" : split ? "生效日期" : "成交日期"}<input type="date" name="day" required defaultValue={localToday()} max={localToday()}/></label>
      {split ? <>
        <label>新股数 ÷ 原股数<input name="quantity" required type="number" min="0.000001" step="0.000001" placeholder="1 拆 2 填 2，2 合 1 填 0.5"/></label>
        <input type="hidden" name="price" value="0"/>
        <small className="ledger-note">仅调整股数和均价，持仓总成本与现金不变。请勿重复录入已调整过的拆股。</small>
      </> : <div className="entry-fields">
        <label>数量<input name="quantity" required type="number" min="0.000001" step="0.000001"
          max={kind === "sell" ? quantity : undefined}/></label>
        <label>{opening ? "含费成本均价" : "成交单价"}（{asset.currency}）
          <input name="price" required type="number" min="0.000001" step="0.000001"/></label>
      </div>}
      {!opening && !split && <label>费用（{asset.currency}）<input name="fee" type="number" required min="0" step="0.000001" defaultValue="0"/></label>}
      <label>流水编号<input name="external_id" required maxLength={64} pattern="[A-Za-z0-9_.\-]+" defaultValue={ref}/></label>
      <small className="ledger-note">同户按编号去重。已有来源编号时请填入对应的脱敏编号，可用字母、数字、点、下划线和连字符。</small>
    </div>}
  </>;
}

const header = "external_id,symbol,day,kind,quantity,price,fee\n";

function CsvFields() {
  return <>
    <label>选择 UTF-8 文件<input name="file" type="file" required accept=".csv,text/csv"/></label>
    <div className="ledger-note">
      <a download="pios.csv" href={"data:text/csv;charset=utf-8," + encodeURIComponent(header)}>下载空白模板</a>
      <p>每批最多 500 条，按各标的成交日期升序排列。同户流水编号须唯一，日期使用 YYYY-MM-DD。</p>
      <code>{header}</code>
      <p>类型填写 opening（期初）、buy（买入）、sell（卖出）或 split（拆股）。期初单价含费，fee 填 0。拆股数量填倍率，单价与费用均填 0。</p>
    </div>
  </>;
}

async function csvBody(file: File) {
  if (file.size > 512000) throw new Error("CSV 超过 128000 字符，请拆分后导入");
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error("无法读取 CSV，请确认文件使用 UTF-8 编码");
  }
  if (!text.trim()) throw new Error("文件为空，请选择含流水的 CSV");
  if (text.length > 128000) throw new Error("CSV 超过 128000 字符，请拆分后导入");
  return { text };
}

function Review({ preview, account, csv }: { preview: Preview; account: Account; csv: boolean }) {
  const symbols = new Set(preview.rows.map(r => r.symbol));
  return <div className="account-fields">
    <strong>{label(account)} · 待入账 {preview.rows.length} 条</strong>
    <Records headers={[...(csv ? ["行号"] : []), "流水编号", "日期", "标的", "类型", "数量", "单价", "费用"]}
      rows={preview.rows.map(r => [...(csv ? [r.line] : []), r.external_id, r.day, r.symbol, kinds[r.kind],
        r.kind === "split" ? "× " + r.quantity : r.quantity, r.price, r.fee])}/>
    <strong>本户变动后的余额 · 标的原币</strong>
    <Records headers={["标的", "数量", "持仓成本", "累计已实现盈亏"]}
      rows={preview.balances.filter(b => symbols.has(b.symbol)).map(b =>
        [b.symbol, b.quantity, decimal(Number(b.basis), 2), decimal(Number(b.realized), 2)])}/>
  </div>;
}

export function AccountEditor({ action, accounts, initial, choices, assets, close, saved }: Assets & {
  action: Action; accounts: Account[]; initial: string; close: () => void; saved: (message: string, newId?: string, enter?: boolean) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [broker, setBroker] = useState("");
  const [id, setId] = useState(initial || (accounts.length === 1 ? accounts[0].account : ""));
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const account = accounts.find(a => a.account === id);
  const undo = action === "undo";
  const register = action === "register";
  const ready = !!preview?.token;
  useEffect(() => { dialog.current?.showModal(); }, []);
  useEffect(() => {
    dialog.current?.scrollTo(0, 0);
    if (ready) dialog.current?.querySelector("h2")?.focus();
  }, [ready]);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = new FormData(e.currentTarget);
    setError("");
    setBusy(true);
    try {
      if (register) {
        const alias = String(form.get("alias")).trim();
        if (!/^[a-zA-Z\u4e00-\u9fff][a-zA-Z0-9_\-\u4e00-\u9fff]{0,31}$/.test(alias))
          throw new Error("别名须以汉字或字母开头，可含数字、下划线和连字符");
        const enter = (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "enter";
        const broker_name = broker === "OTHER" ? String(form.get("broker_name")).trim() : undefined;
        const created = await postLocal<{id:string}>("accounts", { broker, broker_name, alias });
        saved("已登记账户 · " + alias, created.id, enter);
        return;
      }
      if (!account) return;
      const path = "accounts/" + account.account;
      if (undo) {
        if (!account.last_batch) return;
        await postLocal(path + "/undo", { batch: account.last_batch, revision: account.revision });
        saved(label(account) + " · 已撤销最近一批，余额已重新计算");
      } else if (preview?.token) {
        await postLocal(path + "/confirm", { token: preview.token });
        saved(label(account) + " · 已记入 " + preview.rows.length + " 条流水");
      } else {
        const body = action === "csv" ? await csvBody(form.get("file") as File) : Object.fromEntries(form);
        if (action === "manual" && !form.get("symbol")) throw new Error("请选择标的");
        setPreview(await postLocal<Preview>(path + "/preview", body));
      }
    } catch (err) {
      setPreview(null);
      setError(err instanceof TypeError ? "连接异常，请刷新核对入账状态后再操作" : (err as Error).message);
    } finally { setBusy(false); }
  }

  return <dialog ref={dialog} className={"watch-editor ledger-editor account-editor" + (ready ? " reviewing" : "")}
    aria-labelledby="account-title" onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
    <form onSubmit={submit}>
      <header><h2 id="account-title" tabIndex={-1}>{ready ? "核对入账明细" : titles[action]}</h2>
        <button type="button" className="icon-button" disabled={busy} aria-label="关闭" onClick={close}><X size={18}/></button>
      </header>
      <fieldset className="account-fields" disabled={busy || ready} hidden={ready}
        onChange={() => { setPreview(null); setError(""); }}>
        {register ? <>
          <label>券商<select name="broker" value={broker} onChange={e => setBroker(e.target.value)} required>
            <option value="" disabled>选择券商</option>
            {Object.entries(brokers).map(([code, name]) => <option key={code} value={code}>{code === "OTHER" ? name : name + " · " + code}</option>)}
          </select></label>
          {broker === "OTHER" && <label>券商名称<input name="broker_name" required maxLength={40}
            autoComplete="off" placeholder="例如 华盛证券" list="known-brokers"/>
            <datalist id="known-brokers">
              {[...new Set(accounts.map(a => a.broker))].filter(b => !Object.hasOwn(brokers,b))
                .map(b => <option key={b} value={b}/>)}
            </datalist>
          </label>}
          <label>账户别名<input name="alias" maxLength={32} required autoComplete="off" placeholder="例如 美股核心仓"/></label>
          <small className="ledger-note">手动记账，无需连接券商。请使用唯一别名，不要填写真实账号或凭据。</small>
        </> : <>
          <label>券商账户<select value={id} required onChange={e => setId(e.target.value)}>
            <option value="" disabled>选择目标账户</option>
            {accounts.map(a => <option key={a.account} value={a.account} disabled={undo && !a.last_batch}>{label(a)}</option>)}
          </select></label>
          {account && (undo ? <div className="ledger-note">
            <strong>{label(account)} · {account.last_import?.size} 条流水</strong>
            <p>{account.last_import?.symbols.join("、")} · {account.last_import?.created_at} UTC</p>
            撤销后将重新计算该户余额，原流水保留撤销标记。
          </div> : action === "csv" ? <CsvFields key={id}/> :
            <ManualFields key={id} account={account} choices={choices} assets={assets}/>)}
        </>}
      </fieldset>
      {preview && account && (ready ? <Review preview={preview} account={account} csv={action === "csv"}/> :
        <div role="alert">
          {action === "csv" ? <>
            <p>以下行需要修改，整批未入账。修改后请重新选择文件。</p>
            <Records headers={["CSV 行号", "问题"]} rows={preview.errors.map(r => [r.line, r.reason])}/>
          </> : preview.errors.map(r => r.reason).join("，")}
        </div>)}
      {error && <div role="alert">{error}</div>}
      <footer>
        {register && choices.length > 0 ? <button type="submit" className="text-command" disabled={busy}>仅登记账户</button> :
        ready ? <button className="text-command" type="button" disabled={busy} onClick={() => setPreview(null)}>返回修改</button> :
          <span className="ledger-note">仅本地记账，不会下单</span>}
        <button className="primary-button" value={register && choices.length ? "enter" : undefined} disabled={busy || (!register && !account) || (undo && !account?.last_batch)}>
          {busy ? "处理中…" : register ? (choices.length ? "登记并录入持仓" : "确认登记") : undo ? "确认撤销" : ready ? "确认入账" : "预览流水"}
        </button>
      </footer>
    </form>
  </dialog>;
}
