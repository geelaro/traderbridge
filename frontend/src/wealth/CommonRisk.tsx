import { useState } from "react";
import { postLocal } from "../api";
import type { Report } from "./ContributionPanel";
import { dimensions, example } from "./disclosure";

type Group = keyof typeof dimensions;
type Row = {label:string|null; direct:string; indirect:string; total:string; pct:string; loss?:string; loss_pct?:string};
type Fund = {name:string; identifier:string; exchange:string; source:string;
  edition:{available:string; disclosed:string; revision:number}|null};
export type Exposure = {
  drop_pct:string; fund_value:string; coverage_pct:string|null; unknown:string;
  residuals:Record<string,string>; selected:Record<string,Fund>; groups:Record<Group,Row[]>;
};
const amount=(v:string)=>Number(v).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:6});
const pct=(v:string)=>Number(v).toLocaleString("zh-CN",{maximumFractionDigits:4})+"%";

function Groups({table:t}:{table:Exposure}) {
  const [group,choose]=useState<Group>("factor");
  const [query,search]=useState("");
  const [limit,more]=useState(20);
  const rows=t.groups[group];
  const unknown=rows.find(r=>r.label==null);
  const visible=rows.filter(r=>r.label && r.label.toUpperCase().includes(query.trim().toUpperCase()))
    .sort((a,b)=>Number(b.total)-Number(a.total));
  const peak=Number(visible[0]?.total||1);
  return <>
    <div className="wealth-metrics">
      <section><h2>ETF 市值 · USD</h2><strong>{amount(t.fund_value)}</strong></section>
      <section><h2>成分披露覆盖率</h2><strong>{t.coverage_pct==null?"—":pct(t.coverage_pct)}</strong></section>
      <section><h2>未穿透 · USD</h2><strong>{amount(t.unknown)}</strong></section>
    </div>
    {Number(t.unknown)>0 && <p className="w-warning">披露不完整。下方波动率和风险贡献仅代表已知部分，未披露金额不计入情景损失。</p>}
    <details><summary>基金身份及披露来源 · {Object.keys(t.selected).length} 只</summary>
      {Object.entries(t.selected).map(([s,f])=><p key={s}><b>{s} · {f.name}</b>　{f.exchange} · {f.identifier}<br/>
        {f.source} · {f.edition?"披露 "+f.edition.disclosed+" · 可获知 "+f.edition.available+" · V"+f.edition.revision:"估值日无可用披露"}
        {" · 未穿透 "+amount(t.residuals[s])+" USD"}</p>)}
    </details>
    <div className="w-actions">
      <select aria-label="共同风险维度" value={group} onChange={e=>{choose(e.target.value as Group);search("");more(20)}}>
        {Object.entries(dimensions).map(([id,title])=><option key={id} value={id}>{title}</option>)}
      </select>
      <input aria-label="筛选共同敞口" placeholder={"搜索"+dimensions[group]} type="search" value={query} onChange={e=>{search(e.target.value);more(20)}}/>
    </div>
    <p>每行独立模拟该组下跌 {pct(t.drop_pct)}。各组可能重叠，损失不可相加。比例以可投资净资产为基数。</p>
    <p className="rc-key"><span>直接持有</span><span>通过 ETF 持有</span>
      {unknown && Number(unknown.total)>0 && <b className="w-warning">未披露或未分类 {amount(unknown.total)} USD</b>}</p>
    {!visible.length && <p role="status">{query?"没有匹配的敞口":"该维度暂无已知分类，请核对成分与股票标签。"}</p>}
    {visible.slice(0,limit).map(r=><div key={r.label} className="rc-exposure">
      <div><b>{r.label}</b><div className="rc-track" aria-hidden="true">
        <i className="risk" style={{width:Number(r.direct)/peak*100+"%"}}/>
        <i className="weight" style={{left:Number(r.direct)/peak*100+"%",width:Number(r.indirect)/peak*100+"%"}}/>
      </div><small>直接 {amount(r.direct)} · 间接 {amount(r.indirect)}</small></div>
      <div><small>敞口 · USD</small><b>{amount(r.total)}</b>{pct(r.pct)}</div>
      <div><small>情景损失 · USD</small><b>{amount(r.loss!)}</b>{pct(r.loss_pct!)}</div>
    </div>)}
    {visible.length>limit && <button onClick={()=>more(limit+20)}>显示更多 · 剩余 {visible.length-limit} 项</button>}
  </>;
}

export default function CommonRisk({base,table,update}:{base:Report;table?:Exposure;update:(report:Report|null)=>void}) {
  const [file,setFile]=useState<File>();
  const [drop,setDrop]=useState("10");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  async function run(){
    if(!file)return;
    setBusy(true);setError("");update(null);
    try {
      const body=JSON.parse(await file.text());
      if(!body?.stocks || !body.funds || "version" in body)throw new Error("请使用含 stocks 和 funds 的成分文件，页面会自动绑定估值版本。");
      const result=await postLocal<Report>("accounts/wealth/risk-contribution/exposure",{
        stocks:body.stocks,funds:body.funds,version:base.wealth_version,budget_version:base.budget_version,drop_pct:drop});
      if(!result.exposure)throw new Error(result.issues.join("、")||"请刷新估值后重新计算");
      update(result);
    }catch(e){setError(e instanceof SyntaxError?"文件不是有效的 JSON":e instanceof Error?e.message:"分析失败")}
    finally{setBusy(false)}
  }
  return <section>
    <div className="w-row"><h2>ETF 穿透与共同风险</h2>
      {table?<button onClick={()=>update(null)}>返回直接持仓</button>:
        <a href={"data:application/json;charset=utf-8,"+encodeURIComponent(JSON.stringify(example,null,2))} download="exposure-example.json">下载成分示例</a>}
    </div>
    <p>导入 ETF 穿透页的 JSON 文件，标明每只可投资证券的类型和底层股票币种。冲击跌幅为假设值，文件仅用于本次分析。</p>
    <form className="rc-upload" onSubmit={e=>{e.preventDefault();void run()}}>
      <label>基金成分与股票分类<input required type="file" disabled={busy} accept=".json,application/json"
        onChange={e=>{setFile(e.target.files?.[0]);update(null);setError("")}}/></label>
      <label>冲击跌幅（%）<input required type="number" min="0.0001" max="100" step="0.0001" value={drop} disabled={busy}
        onChange={e=>{setDrop(e.target.value);update(null)}}/></label>
      <button className="w-primary" disabled={busy||!file}>分析共同风险</button>
    </form>
    {busy && <p role="status">正在核对披露版本与底层持仓…</p>}
    {error && <p role="alert">{error}</p>}
    {table && <Groups table={table}/>}
  </section>;
}
