import { useState } from "react";
import { useApiResource } from "../api";
import CommonRisk, {type Exposure} from "./CommonRisk";
import "./contribution.css";

type Metrics = {
  annual_volatility:number; weights:number[]; contributions:number[];
  volatilities:number[]; correlations:(number|null)[][];
};
type Period = {
  window:number; start:string; end:string; samples:number; coverage:number;
  missing:Record<string,string[]>; metrics:Metrics|null; issues:string[];
};
export type Report = {
  exposure?:Exposure;
  day:string; base:string; wealth_version:number; budget_version:number; scope:string;
  investable:string|null; liquidity:string|null; debt:string|null;
  pending:{id:number;symbol:string;amount:string;base:string}[];
  budget_limits:{name:string;ceiling:string;current:string;pending:string;left:string}[];
  issues:string[]; budget_issues:string[]; windows:Period[];
  symbols:string[]; values:string[]; sources:Record<string,(string|null)[]>;
  valuation_marks:Record<string,{day:string;source:string;value:string}>;
  sessions:string[]; price_revision:string; engine:string;
};
const percent = (n:number)=> (100*n).toFixed(2)+"%";
const money = (n:string|null)=>n==null?"—":Number(n).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2});

function Matrix({symbols,metrics}:{symbols:string[];metrics:Metrics}) {
  const large=symbols.length>24;
  const [focus,setFocus]=useState(large?symbols[0]:"");
  const indices=symbols.map((_,i)=>i);
  const selected=large?Math.max(0,symbols.indexOf(focus)):symbols.indexOf(focus);
  const columns=selected>=0?[selected]:indices;
  return <section>
    <div className="w-row"><h2>收益相关性</h2>
      <select aria-label="相关性对照标的" value={focus} onChange={e=>setFocus(e.target.value)}>
        {!large && <option value="">全部标的</option>}
        {symbols.map(s=><option key={s}>{s}</option>)}
      </select>
    </div>
    <p>{large && "标的超过 24 个，请选择一个标的与全部持仓对照。"}蓝色表示负相关，青色表示正相关。颜色越深，相关性越强。零波动时显示 —。</p>
    <div className="rc-scroll" tabIndex={0} role="region" aria-label="相关性矩阵">
      <table><thead><tr><th scope="col">标的</th>{columns.map(j=><th scope="col" key={j}>{symbols[j]}</th>)}</tr></thead>
        <tbody>{indices.map(i=><tr key={i}><th scope="row">{symbols[i]}</th>
          {columns.map(j=>{
            const v=metrics.correlations[i][j];
            const bg=v==null||i===j?undefined:"color-mix(in srgb, "+(v<0?"#5983ee":"#12af93")+" "+Math.abs(v)*45+"%, var(--surface))";
            return <td key={j} style={{background:bg}}>{v==null?"—":v.toFixed(2)}</td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}

function Breakdown({data,period,metrics:m}:{data:Report;period:Period;metrics:Metrics}) {
  const [query,search]=useState("");
  const [sort,order]=useState("risk");
  const rows=data.symbols.map((symbol,i)=>({symbol,i,risk:m.contributions[i],weight:m.weights[i],vol:m.volatilities[i]}))
    .sort((a,b)=>sort==="weight"?b.weight-a.weight:sort==="vol"?b.vol-a.vol:b.risk-a.risk);
  const peak=Math.max(...m.contributions);
  const visible=rows.filter(r=>r.symbol.toUpperCase().includes(query.trim().toUpperCase()));
  const low=Math.min(0,...m.contributions);
  const span=Math.max(...m.weights,...m.contributions)-low;
  const zero=-low/span*100;
  function bar(v:number,kind:string) {
    return <div className="rc-track" aria-hidden="true">
      <i className={v<0?"negative":kind} style={{left:(Math.min(0,v)-low)/span*100+"%",width:Math.abs(v)/span*100+"%"}}/>
      <span style={{left:zero+"%"}}/>
    </div>;
  }
  return <>
    <div className="wealth-metrics">
      <section><h2>{data.exposure?"已知底层年化波动率":"组合年化波动率"}</h2><strong>{percent(m.annual_volatility)}</strong><small>按 252 个交易日年化</small></section>
      <section><h2>风险贡献最高 · {rows.find(r=>r.risk===peak)?.symbol}</h2>
        <strong>{percent(peak)}</strong><small>{data.exposure?"占已知底层方差的比例":"占组合方差的比例"}</small></section>
      <section><h2>可投资净资产 · USD</h2><strong>{money(data.investable)}</strong><small>持仓权重的计算基数</small></section>
    </div>
    <section>
      <div className="w-row"><h2>风险贡献与资金权重</h2>
        <div className="rc-tools">
          <input type="search" placeholder="搜索标的" aria-label="搜索风险标的" value={query} onChange={e=>search(e.target.value)}/>
          <select aria-label="排序方式" value={sort} onChange={e=>order(e.target.value)}>
            <option value="risk">风险贡献从高到低</option><option value="weight">资金权重从高到低</option><option value="vol">年化波动从高到低</option>
          </select>
        </div>
      </div>
      <p className="rc-key"><span>风险贡献</span><span>资金权重</span>{low<0&&<span>负贡献</span>}</p>
      <p>负贡献表示该标的在此窗口内抵消了部分组合波动。展开标的可核对行情来源。</p>
      {!visible.length && <p role="status">没有匹配的标的。<button onClick={()=>search("")}>清空搜索</button></p>}
      {visible.map(({symbol:s,i,risk,weight,vol})=>{
        const mark=data.valuation_marks[s];
        return <details key={s}>
          <summary><span className="rc-line">
            <span><b>{s}</b><small>年化波动 {percent(vol)}</small></span>
            <span className="rc-bars">{bar(risk,"risk")}{bar(weight,"weight")}</span>
            <span className="rc-numbers"><b aria-label={"风险贡献 "+percent(risk)}>{percent(risk)}</b>
              <small aria-label={"资金权重 "+percent(weight)}>{percent(weight)}</small></span>
          </span></summary>
          <p>市值 {money(data.values[i])} USD{mark && <> · 直接持仓单价 {mark.value} USD · {mark.day} · {mark.source}</>}</p>
          <p>窗口行情来源 · {[...new Set(data.sources[s].slice(-period.window-1))].join("、")}</p>
        </details>;
      })}
    </section>
    {data.symbols.length>1 && <Matrix symbols={data.symbols} metrics={m}/>}
  </>;
}

export default function ContributionPanel({back,budget}:{back:()=>void;budget:()=>void}) {
  const [revision,reload]=useState(0);
  const [size,choose]=useState(20);
  const [analysis,setAnalysis]=useState<{revision:number;report:Report|null}>();
  const expanded=analysis?.revision===revision?analysis.report:null;
  const {data:base,loading,error}=useApiResource<Report>("/api/v1/accounts/wealth/risk-contribution",revision);
  const data=expanded??base;
  const needsSetup=error?.includes("请先") && error.includes("财富估值");
  const period=data?.windows.find(w=>w.window===size);
  return <div className="rc">
    <div className="w-row">
      <button onClick={back}>← 财富战略</button>
      <div className="rc-tools">{[20,60].map(n=><button key={n} aria-pressed={n===size} onClick={()=>choose(n)}>{n} 日</button>)}
        <button disabled={loading} onClick={()=>reload(n=>n+1)}>刷新分析</button></div>
    </div>
    {loading?<p role="status">正在核对持仓与收盘价…</p>:error?<section>
      <p role="alert">{error}</p>
      {needsSetup && <p>如尚未登记账户，请先到<a href="/holdings">真实持仓</a>录入。已有账户可返回财富战略，在「管理资产与目标」中核对并保存。</p>}
      <button onClick={()=>reload(n=>n+1)}>重试</button></section>:data && <>
      <p>估值 {data.day} · 财富版本 V{data.wealth_version}　{data.scope}</p>
      {base && !!base.windows.length && <CommonRisk key={revision} base={base} table={data.exposure} update={report=>setAnalysis({revision,report})}/>}
      {data.issues.map(t=><p role="alert" key={t}>{t}</p>)}
      {period && <>
        <p aria-live="polite">{period.start} 至 {period.end}　有效收益样本 {period.samples} / {size}　覆盖率 {percent(period.coverage)}</p>
        {period.metrics?<Breakdown key={data.exposure?"funds":"direct"} data={data} period={period} metrics={period.metrics}/>:<section>
          <h2>{size} 日风险暂不可用</h2>
          {period.issues.map(t=><p role="alert" key={t}>{t}</p>)}
          {Object.entries(period.missing).map(([s,days])=><details key={s}>
            <summary>{s} · 缺少 {days.length} 个收盘价</summary><p>{days.join("、")}</p></details>)}
        </section>}
      </>}
      <section>
        <div className="w-row"><h2>现金与风险预算 · {data.base}</h2><button onClick={budget}>组合风险预算 →</button></div>
        <p>可用流动性 {money(data.liquidity)}　负债 {money(data.debt)}　在途计划 {data.pending.length} 笔</p>
        {data.budget_issues.filter(t=>!data.issues.includes(t)).map(t=><p className="w-warning" key={t}>{t}</p>)}
        {data.pending.map(p=><p key={p.id}>#{p.id} · {p.symbol}　{money(p.amount)} {p.base}</p>)}
        {!!data.budget_limits.length && <details><summary>限额与剩余额度 · V{data.budget_version}</summary>
          {data.budget_limits.map(l=><p key={l.name}>{l.name} · 限额 {money(l.ceiling)}　当前 {money(l.current)}　在途 {money(l.pending)}　剩余 {money(l.left)}</p>)}</details>}
        {period && <details><summary>计算口径与行情版本</summary>
          <p>按已确认的持仓权重计算相邻收盘价收益，在途计划未计入持仓。统计风险贡献仅供分析，交易额度以已批准的风险预算为准。</p>
          <small>计算版本 {data.engine} · 行情摘要 {data.price_revision}</small></details>}
      </section>
    </>}
  </div>;
}
