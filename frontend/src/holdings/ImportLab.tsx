import { useRef, useState } from "react";
import { postLocal, submitLocal, useApiResource } from "../api";
import { SectionHeader, LoadingBlock, ErrorBlock } from "../components/Shared";
import { Records } from "../components/Records";
import { kinds, type Kind } from "./book";

type Totals = { symbol: string; quantity: string; basis: string; realized: string };
type Batch = { batch: string; created_at: string; size: number; undone_at: string | null };
type Account = { revision: number; balances: Totals[]; batches: Batch[] };
type Preview = {
  token: string | null;
  errors: {line: number; reason: string}[];
  rows: {line: number; external_id: string; symbol: string; day: string; kind: Kind;
         quantity: string; price: string; fee: string}[];
  balances: Totals[];
};

const sample = "external_id,symbol,day,kind,quantity,price,fee\n" +
  "demo-1,GOOGL,2025-02-03,opening,10,50,0\ndemo-2,GOOGL,2025-02-04,sell,2,60,1\n";

export default function ImportLab() {
  const [account, setAccount] = useState("A");
  const [busy, setBusy] = useState(false);
  return <section className="workspace-section import-lab">
    <SectionHeader title="分户导入演练" subtitle="仅用样本数据，退出演练服务后清空">
      <div className="segmented-control" role="group" aria-label="测试账户">
        {["A", "B"].map(id => <button key={id} disabled={busy} className={id === account ? "active" : ""}
          aria-pressed={id === account} onClick={() => setAccount(id)}>账户 {id}</button>)}
      </div>
    </SectionHeader>
    <AccountPanel key={account} account={account} busy={busy} setBusy={setBusy}/>
  </section>;
}

function AccountPanel({account, busy, setBusy}: {
  account: string; busy: boolean; setBusy: (value: boolean) => void;
}) {
  const path = "sandbox/accounts/" + account;
  const input = useRef<HTMLInputElement>(null);
  const [filename, setFilename] = useState("");
  const [revision, refresh] = useState(0);
  const {data, loading, error} = useApiResource<Account>("/api/v1/" + path, revision);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState("");
  const latest = data?.batches.find(b => !b.undone_at);

  async function perform(action: "preview" | "confirm" | "undo", file?: File) {
    if (busy || !data) return;
    if (action === "undo" && !window.confirm("撤销账户 " + account + " 最近一批导入的 " + latest?.size + " 条流水？")) return;
    setBusy(true);
    setProblem("");
    setMessage("");
    setPreview(null);
    try {
      if (file) {
        setFilename(file.name);
        if (file.size > 128000) throw new Error("请选择不超过 128 KB 的 CSV 文件");
        const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
        setPreview(await postLocal<Preview>(path + "/preview", {text}));
      } else {
        const body = action === "confirm" ? {token: preview?.token} : {batch: latest?.batch, revision: data.revision};
        setMessage(await submitLocal(path + "/" + action, body));
        refresh(n => n + 1);
      }
    } catch (err) {
      setProblem(err instanceof TypeError ? "请检查网络连接及文件的 UTF-8 编码" : (err as Error).message);
      refresh(n => n + 1);
    } finally { setBusy(false); }
  }

  const totals = preview?.token ? preview.balances : data?.balances ?? [];
  return <>
    <p className="ledger-note">账户 A、B 与下方手工账本分别核算。选择 UTF-8 CSV 先预览，每批最多 500 条。
      {" "}<a download="sample.csv" href={"data:text/csv;charset=utf-8," + encodeURIComponent(sample)}>下载样本</a></p>
    <div className="import-tools">
      <button className="secondary-button" disabled={busy || !data} onClick={() => input.current?.click()}>选择 CSV 预览</button>
      {preview && <span className="ledger-note">{filename}</span>}
      <input ref={input} hidden type="file" aria-label="预览 CSV" accept=".csv" disabled={busy || !data}
        onChange={e => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) void perform("preview", file);
        }}/>
      {latest && !preview && <button className="text-command" disabled={busy}
        onClick={() => perform("undo")}>撤销最近一批（{latest.size} 条）</button>}
    </div>
    {problem && <p role="alert">{problem}</p>}
    {(busy || message) && <p role="status">{busy ? "处理中…" : message}</p>}
    {error && <ErrorBlock message={error} onRetry={() => refresh(n => n + 1)}/>}
    {loading && <LoadingBlock rows={1}/>}
    {preview && <>
      {preview.errors.length ? <>
        <p role="alert">有 {preview.errors.length} 行需要修改，整批未写入。修改后请重新选择文件。</p>
        <Records headers={["CSV 行号", "问题"]} rows={preview.errors.map(e => [e.line, e.reason])}/>
      </> : <>
        <h3>流水预览 · {preview.rows.length} 条</h3>
        <Records headers={["行号", "流水编号", "日期", "标的", "类型", "数量", "单价", "费用"]}
          rows={preview.rows.map(r => [r.line, r.external_id, r.day, r.symbol, kinds[r.kind], r.quantity, r.price, r.fee])}/>
      </>}
    </>}
    {!!totals.length && <>
      <h3>账户 {account} · {preview?.token ? "预计导入后" : "当前余额"}</h3>
      <Records headers={["标的", "数量", "总成本", "已实现盈亏"]}
        rows={totals.map(r => [r.symbol, r.quantity, r.basis, r.realized])}/>
    </>}
    {preview ? <div className="import-tools">
      {preview.token && <button className="primary-button" disabled={busy}
        onClick={() => perform("confirm")}>确认导入账户 {account}</button>}
      <button className="text-command" disabled={busy} onClick={() => setPreview(null)}>关闭预览</button>
    </div> : !!data?.batches.length && <details>
      <summary>批次记录（{data.batches.length}）</summary>
      <Records headers={["批次", "导入时间 UTC", "条数", "状态"]}
        rows={data.batches.map(b => [b.batch.slice(0, 8), b.created_at, b.size, b.undone_at ? "已撤销" : "已入账"])}/>
    </details>}
  </>;
}
