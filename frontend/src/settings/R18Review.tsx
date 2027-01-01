import {useState, type FormEvent} from "react";
import {postLocal} from "../api";

export type Strategy = {run_id:string; head:string; side:string|null; count:number; day:string|null; state:string};
type Preview = {token:string; receipts:Record<string,Record<string,string>>; count:number};
type Props = {strategy:Strategy; revision:string; blocked:boolean; monitor?:string; refresh:()=>Promise<void>};
const states:Record<string,string> = {
  WAITING_INPUT:"等待首日观测", NOT_ENOUGH_OBSERVATIONS:"样本积累中", PROSPECTIVE_OBSERVING:"持续观察",
  REVIEW_REQUIRED:"暂停待复核", INVALIDATED:"已失效", INPUT_BEHIND:"待补充观测", INPUT_BLOCKED:"时点证据校验失败",
};
const fields = [
  ["day","交易日","date"],["source","研究来源或记录编号","text"],
  ["signal_at","信号时间（含时区）","text"],["observed","观测时间（含时区）","text"],
  ["p","策略日收益","number"],["b0","原组合日收益","number"],["b2","固定现金 20% 日收益","number"],
  ["rf","无风险日收益","number"],["turnover","换手率","number"],["gross_bp","总敞口（基点）","integer"],
  ["nav","净资产","integer"],["trade","成交绝对额","integer"],["cost","单边费用（未知留空）","integer"],
  ["new_debt","新增负债","integer"],
];

export default function R18Review({strategy:s,revision,blocked,monitor,refresh}:Props) {
  const [preview,setPreview]=useState<Preview|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [verified,setVerified]=useState(false);
  const paused=["REVIEW_REQUIRED","INVALIDATED"].includes(s.state);
  const status=monitor==="INPUT_BLOCKED"||(!paused&&monitor==="INPUT_BEHIND")?monitor:s.state;
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(busy||blocked||paused) return;
    const form=new FormData(event.currentTarget);
    setBusy(true);setError("");
    try {
      if(preview) {
        if(!verified) return;
        await postLocal("config/r18/confirm",{token:preview.token,verified});
        setPreview(null);setVerified(false);
        await refresh();
      } else {
        const row:Record<string,unknown>={signal:form.has("signal")};
        for(const [key,,type] of fields) {
          const value=String(form.get(key)).trim();
          row[key]=type==="number"||key==="gross_bp"?Number(value):value||null;
        }
        setPreview(await postLocal<Preview>("config/r18/preview",{
          run_id:s.run_id,head:s.head,revision,side:s.side||form.get("side"),row,
          risk:form.has("risk"),falsified:form.has("falsified"),
        }));
      }
    } catch(e) {
      setPreview(null);setVerified(false);
      setError(e instanceof Error?e.message:"操作未完成，请刷新状态");
    } finally {setBusy(false)}
  }
  return <section className="r18-review">
    <header><h2>策略观测</h2><strong role="status" data-state={status}>{states[status]??status}</strong></header>
    <p>已确认 {s.count} 日{s.day&&" · 截至 "+s.day}　观察窗口 63 / 126 / 252 个交易日</p>
    <p>自动采集时会核对已确认的观测。每日收益、费用与信号需独立核实，行情不会自动生成策略收益。</p>
    {paused?<p className="r18-problem">已暂停追加，请先复核原始研究记录。当前版本不会自动恢复。</p>:
    <details><summary>录入并核对下一交易日</summary>
      <form onSubmit={submit}>
        <p>按美股交易日从 2027-01-04 连续追加。时间使用 ISO 8601 格式，含 Z 或时区偏移。收益和换手用小数，金额用微美元整数（1 美元 = 1,000,000 微美元）。</p>
        <fieldset disabled={!!preview||busy||blocked}>
          <label>研究情景<select name="side" required defaultValue={s.side??""} disabled={!!s.side}>
            <option value="">选择情景，首次确认后锁定</option><option value="U">U · 无初始杠杆</option>
            <option value="L">L · 有初始杠杆</option></select></label>
          <div className="r18-fields">{fields.map(([key,label,type])=>
            <label key={key}>{label}<input name={key} required={key!=="cost"} maxLength={key==="source"?200:40}
              type={type==="integer"?"text":type} step={type==="number"?"any":undefined}
              inputMode={type==="integer"?"numeric":undefined} pattern={type==="integer"?"0|[1-9][0-9]*":undefined}
              placeholder={["signal_at","observed"].includes(key)?"YYYY-MM-DDThh:mm:ssZ":undefined}/></label>)}</div>
          <div className="r18-flags">{[["signal","有信号"],["risk","风险越界"],["falsified","假设已证伪"]].map(([name,title])=>
            <label key={name}><input type="checkbox" name={name}/>{title}</label>)}</div>
        </fieldset>
        {error&&<p role="alert">{error}</p>}
        {preview&&<>
          <strong>第 {preview.count} 日 · 双源回执已匹配</strong>
          <p>预览 15 分钟内有效。回执只核对当时能否取得行情，费用留空会记为未知。</p>
          {Object.entries(preview.receipts).map(([k,v])=><p key={k}>{k==="signal_at"?"信号":"收盘"} · VIX {v.VIX} · SPY {v.SPY}</p>)}
          <label className="r18-check"><input type="checkbox" checked={verified} onChange={e=>setVerified(e.target.checked)}/>
            我已核实来源、价格、收益、费用及批准信息，同意追加至独立研究库。确认后不可改写。</label>
        </>}
        <footer>
          {preview&&<button type="button" disabled={busy} onClick={()=>{setPreview(null);setVerified(false)}}>返回修改</button>}
          <button className="primary-button" disabled={busy||blocked||!!preview&&!verified} type="submit">
            {busy?"处理中…":preview?"确认并评估":"预览观测"}</button>
        </footer>
      </form>
    </details>}
  </section>;
}
