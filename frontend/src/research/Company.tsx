import {useEffect,useState} from "react";
import {useApiResource} from "../api";
import {ErrorBlock,LoadingBlock} from "../components/Shared";
import EvidenceEditor,{companySections,EvidenceDetail,stamp,type Revision,type Assets,type Section} from "./EvidenceEditor";
import "./evidence.css";
import "./company.css";

type Mark={close:string;source:string}|null;
type Pair={stock:Mark;benchmark:Mark};
type Window=Pair & {days:number;end:string|null;stock_pct?:string;benchmark_pct?:string;gap_pp?:string;issue?:string};
type Report={
  assets:Assets;periods:string[];period:string|null;cutoff:string;can_edit:boolean;engine:string|null;
  sections:Record<Section,Revision[]>;gaps:{actual_id:string;expected:Revision|null;gap:string|null}[];
  valuation:{source:string;basis:string;day:string;start:string;pe:string;rank_pct:string|null;growth_pct:number;samples:number}|null;
  reaction:(Pair & {start:string;issue?:string;windows:Window[]})|null;
};
type Props={targetDate:string;refreshKey:number;onRetry:()=>void};
const sections=Object.keys(companySections) as Section[];
const fmt=(v:string)=>v.replace(/(\.\d*?)0+$/,"$1").replace(/\.$/,"");
const money=(v:Mark)=>v?fmt(v.close)+" · "+v.source:"缺价";
const metric=(r:Revision)=>r.observation?.kind==="company"?r.observation.value:null;
const basis=(r:Revision)=>r.observation?.kind==="company"&&r.observation.basis==="adjusted"?"调整后":"GAAP";

function ReportView({targetDate,refreshKey,onRetry}:Props) {
  const [asset,choose]=useState("research:alphabet-a");
  const [benchmark,compare]=useState("SPY");
  const [period,select]=useState("");
  const [minute,at]=useState("");
  const [section,change]=useState<Section>("thesis");
  const [edit,open]=useState<Revision|"new"|null>(null);
  const [count,reload]=useState(0);
  const [notice,notify]=useState("");
  const url="/api/v1/research/company?"+new URLSearchParams({day:targetDate,asset_id:asset,benchmark,
    ...(period?{period}:{}),...(minute?{minute}:{})});
  const {data,loading,error}=useApiResource<Report>(url,refreshKey+count);
  useEffect(()=>{if(edit) document.querySelector<HTMLElement>(".ev-editor h3")?.focus();},[edit]);
  if(loading) return <LoadingBlock rows={5}/>;
  if(error||!data) return <ErrorBlock message={error??"公司报告暂不可用"} onRetry={onRetry}/>;
  const {assets,sections:rows,valuation:v,reaction:r,can_edit}=data;
  const symbol=assets[asset];
  const prior=edit&&edit!=="new"?edit:undefined;
  if(edit&&can_edit) return <section className="evidence">
    <EvidenceEditor prior={prior} assets={assets} asset={asset} companySection={section} period={data.period??""}
      category={prior?.category??(section==="thesis"?"judgment":section==="forecast"?"consensus":"fact")}
      day={targetDate} cancel={()=>open(null)} done={(id,n,key)=>{open(null);choose(id);select(key??"");reload(i=>i+1);notify("已保存证据 V"+n);}}/>
  </section>;
  return <section className="evidence company">
    <div className="ev-heading"><h2>公司深研</h2><small>截至 {stamp(data.cutoff)} · 新加坡时间</small></div>
    <div className="ev-tools" onChange={()=>notify("")}>
      <label>公司<select value={asset} onChange={e=>{choose(e.target.value);select("");}}>
        {Object.entries(assets).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label>
      <label>财期<select value={data.period??""} disabled={!data.period} onChange={e=>select(e.target.value)}>
        {!data.period&&<option value="">暂无财期</option>}
        {data.periods.map(k=><option key={k}>{k}</option>)}</select></label>
      <label>比较基准<select value={benchmark} onChange={e=>compare(e.target.value)}>
        {["SPY","QQQ","VGT","SMH"].map(k=><option key={k}>{k}</option>)}</select></label>
      <label>回放至分钟末<input type="time" value={minute} onChange={e=>{at(e.target.value);select("");}}/></label>
      {minute&&<button onClick={()=>at("")}>清除时点</button>}
      {can_edit&&<>
        <label>资料类型<select value={section} onChange={e=>change(e.target.value as Section)}>
          {sections.map(k=><option key={k} value={k}>{companySections[k]}</option>)}</select></label>
        <button className="primary-button" onClick={()=>open("new")}>新增资料</button>
      </>}
    </div>
    {notice&&<p role="status">{notice}</p>}
    {!data.engine&&<p role="alert">需要 pios_core 0.6.0 或更新版本才能计算预期差、分位及相对收益。</p>}
    {!data.period?<p className="ev-empty">{symbol} 在该时点暂无公司资料。</p>:<>
      <h3>{symbol} · {data.period} 预期差</h3>
      <p>以首次财报发布前已保存的同口径共识为准。每股收益以美元计。</p>
      {!data.gaps.length&&<p>缺少可用的财报实绩。</p>}
      {data.gaps.map(g=>{
        const actual=rows.earnings.find(a=>a.id===g.actual_id)!;
        return <div key={g.actual_id}>
          <dl className="company-metrics">
            <div><dt>{basis(actual)} 实绩</dt><dd>{metric(actual)}</dd></div>
            <div><dt>发布前共识</dt><dd>{g.expected?metric(g.expected):"缺少记录"}</dd></div>
            <div><dt>实绩减共识</dt><dd>{g.gap?fmt(g.gap):"—"}</dd></div>
          </dl>
          <small>{actual.source} · 发布于 {stamp(actual.published_at)}</small>
          {g.expected&&<details><summary>查看当时的共识 · V{g.expected.version}</summary>
            <EvidenceDetail item={g.expected} assets={assets}/></details>}
        </div>;
      })}
      <h3>估值与隐含增长</h3>
      {v?<>
        <dl className="company-metrics">
          <div><dt>滚动市盈率</dt><dd>{v.pe} 倍</dd></div>
          <div><dt>历史分位 · {v.samples} 个样本</dt><dd>{v.rank_pct?fmt(v.rank_pct)+"%":v.samples<2?"样本不足":"—"}</dd></div>
          <div><dt>五年隐含年增长</dt><dd>{v.growth_pct}%</dd></div>
        </dl>
        <p>{v.start} 至 {v.day} · {v.source} · {v.basis==="GAAP"?"GAAP":"调整后"}。分位按同源样本中不高于当期的比例计算。假设年回报 10%，期末市盈率 25 倍。</p>
      </>:<p>本财期暂无可用的正市盈率快照。</p>}
      <h3>财报后的市场反应</h3>
      {!r||r.issue?<p>{r?.issue??"缺少可用的发布时间。"}</p>:<>
        <p>发布前收盘 · {r.start}　{symbol} {money(r.stock)}　{benchmark} {money(r.benchmark)}</p>
        <table><thead><tr><th>交易日</th><th>{symbol}</th><th>{benchmark}</th><th>超额百分点</th></tr></thead>
          <tbody>{r.windows.map(w=><tr key={w.days}><th>+{w.days}<small>{w.end}</small></th>
            <td>{w.stock_pct?fmt(w.stock_pct)+"%":"—"}<small>{w.end&&money(w.stock)}</small></td>
            <td>{w.benchmark_pct?fmt(w.benchmark_pct)+"%":"—"}<small>{w.end&&money(w.benchmark)}</small></td>
            <td>{w.gap_pp?fmt(w.gap_pp):w.issue}</td></tr>)}</tbody>
        </table>
        <p>美股交易日按纽约收盘对齐。使用当前本地缓存的收盘价，不含股息。缓存可能事后修订，未保存当时的行情版本。</p>
      </>}
      <h3>研究资料 · {sections.filter(k=>rows[k].length).length} / {sections.length}</h3>
      {sections.map(k=><div className="company-record" key={k}>
        <b>{companySections[k]}</b><div>
          {!rows[k].length&&<p>暂无资料</p>}
          {rows[k].map(row=><details key={row.id}>
            <summary>{row.statement}<small>{row.source} · {stamp(row.published_at)} · V{row.version}</small></summary>
            <EvidenceDetail item={row} assets={assets}/>
            {can_edit&&<button onClick={()=>open(row)}>修订此条</button>}
          </details>)}
        </div>
      </div>)}
    </>}
  </section>;
}
export default function Company(props:Props) {
  return <ReportView key={props.targetDate} {...props}/>;
}
