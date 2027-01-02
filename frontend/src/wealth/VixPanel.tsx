import { FormEvent, useState } from "react";
import { postLocal, useApiResource } from "../api";

type Mark={close?:string;source?:string;available?:string};
type Coverage={count:number;latest:string|null;sources:string[];gaps:string[]};
type Market={day?:string;previous_day:string;peak_start:string;peak_gaps:number;recent_drawdown:number|null;start:string;current:Mark;previous:Mark;stages:number[];
  changes:(number|null)[];ranks:(number|null)[];ma:number|null;drawdown:number|null;
  vix:Coverage;spy:Coverage;sessions:number;issues:string[];rule:string};
type State={revision:string;market:Market;portfolio:{issues:string[];capital?:string;pending?:string;
  positions:{symbol:string;account:string;alias:string;value:string}[];
  accounts:{id:string;alias:string;cash:string;debt:string}[];limits?:{name:string;left:string}[]}};
type Result={rows:string[][];reason:string;event:string|null;inputs:object};
const amount=(s?:string)=>s==null?"—":Number(s).toLocaleString("zh-CN",{maximumFractionDigits:6});
const pct=(v:number|null)=>v==null?"待核实":(v*100).toFixed(2)+"%";
const money={type:"number",min:0,step:"0.000001",required:true};
const names=["维持原仓","优先偿债","保留现金"];

function Scenario({data}:{data:State}) {
  const p=data.portfolio;
  const [result,set]=useState<Result|null>(null);
  const [busy,wait]=useState(false);
  const [error,fail]=useState("");
  async function run(e:FormEvent<HTMLFormElement>){
    e.preventDefault();
    const f=new FormData(e.currentTarget);
    const t=p.positions[Number(f.get("target"))];
    const frozen=Object.fromEntries(p.accounts.map(a=>[a.id,f.get("freeze"+a.id)]));
    const assigned=Object.fromEntries(p.accounts.map(a=>[a.id,f.get("assigned"+a.id)]));
    wait(true);fail("");set(null);
    try{
      set(await postLocal<Result>("accounts/wealth/vix/simulate",{revision:data.revision,account:t.account,
        symbol:t.symbol,sale:f.get("sale"),cost:f.get("cost"),reason:f.get("reason"),assigned,frozen}));
    }catch(err){fail(err instanceof Error?err.message:String(err))}
    finally{wait(false)}
  }
  return <section><h2>主动仓减仓试算 · USD</h2>
    <p>同一估值下比较三种情景。只偿还卖出账户的融资，余款转为现金。长期核心仓按决策卡复核。</p>
    {p.issues.map((s,i)=><p role="alert" key={i}>{s}</p>)}
    {p.limits?.length ? <p>组合损失预算余量 {amount(p.limits[0].left)} · 可动用现金余量 {amount(p.limits.at(-1)?.left)}</p>:null}
    {!p.issues.length && (!p.positions.length?<p>暂无已分类的可投资主动仓。</p>:data.market.issues.length?
      <p>行情待核实，暂停试算。</p>:<>
      <p>可投资净资产 {amount(p.capital)} · 在途 {amount(p.pending)}。请按账户分配在途金额，合计须与预算一致。冻结金额不含在途和生活预留。</p>
      <form onSubmit={run} onChange={()=>{set(null);fail("")}}><fieldset disabled={busy}>
        <div className="w-grid">{p.accounts.map(a=><div key={a.id}><label>{a.alias} · 现金 {amount(a.cash)} · 融资 {amount(a.debt)}
          <input {...money} name={"freeze"+a.id} placeholder="额外冻结金额"/></label>
          <label>{a.alias} · 在途分配<input {...money} name={"assigned"+a.id}
            defaultValue={p.accounts.length===1?p.pending:Number(p.pending)===0?"0":undefined}/></label></div>)}</div>
        <div className="w-grid">
          <label>主动仓<select required name="target" defaultValue=""><option disabled value="">请选择</option>
            {p.positions.map((t,i)=><option key={i} value={i}>{t.alias} · {t.symbol} · {amount(t.value)}</option>)}</select></label>
          <label>模拟减仓金额<input {...money} min="0.000001" name="sale"/></label>
          <label>预计费用及滑点<input {...money} name="cost"/></label>
        </div>
        <label>维持原仓的理由<input name="reason" required maxLength={300}/></label>
        <button className="w-primary">{busy?"正在模拟…":"比较三种情景"}</button>
      </fieldset></form>
      {error && <p role="alert">{error}</p>}
      {result && <div aria-live="polite" className="candidate-risk vix-comparison">
        <p>维持理由 · {result.reason}</p>
        <div className="vix-scroll" tabIndex={0} role="region" aria-label="逆周期仓位试算结果">
        <table><thead><tr><th>指标</th>{names.map(n=><th key={n}>{n}</th>)}</tr></thead>
          <tbody>{["总敞口","融资","可用现金","压力损失","成本","偿债","可用现金比例"].map((label,i)=>
            <tr key={i}><th scope="row">{label}</th>{result.rows.map((r,j)=><td key={j}>{amount(r[i])}{i===6?"%":""}</td>)}</tr>)}</tbody>
        </table></div>
        <p>总敞口含在途。可用现金已扣生活预留、冻结和在途，比例使用调整前净资产。压力损失按已登记的压力损失率估算。</p>
        <a download={"VIX-"+data.market.day+".json"} href={"data:application/json;charset=utf-8,"+encodeURIComponent(JSON.stringify({data,result},null,2))}>保存本次复核到本机（含分户信息）</a>
      </div>}
    </>)}
  </section>;
}

export default function VixPanel({open,back,budget}:{open?:()=>void;back?:()=>void;budget?:()=>void}){
  const [refresh,reload]=useState(0);
  const {data,loading,error}=useApiResource<State>("/api/v1/accounts/wealth/vix",refresh);
  const m=data?.market;
  return <div className="budget">
    <div className="w-actions">{back && <button onClick={back}>← 财富战略</button>}
      {budget && <button onClick={budget}>组合风险预算 →</button>}
      {open && <button onClick={open}>VIX 与逆周期仓位 →</button>}
      {(!open||error) && <button disabled={loading} onClick={()=>reload(n=>n+1)}>重新核对</button>}</div>
    {loading?<p role="status">正在核对交易日…</p>:error?<p role="alert">{error}</p>:data && m && <>
      <section><h2>{m.day?"VIX 收盘 · "+m.day+" · "+amount(m.current.close):"VIX 暂不可用"}</h2>
        {m.day && <p>{m.previous_day} 至 {m.day} · {amount(m.previous.close)} → {amount(m.current.close)} · 单日 {pct(m.changes[0])}</p>}
        {m.issues.map(s=><p key={s} role="alert">{s}</p>)}
        {m.stages.includes(20) && <p>第一阶段 · 下穿 20，复核融资余额、杠杆上限与战术敞口。</p>}
        {m.stages.includes(16) && <p>第二阶段 · 下穿 16，复核减仓、降低杠杆与保留现金方案。</p>}
        {!m.stages.length && m.day && m.current.close && m.previous.close && <p>未出现新的向下穿越。</p>}
        {!!m.day && (m.changes[0]??0)>0 && <p>VIX 回升，请独立核对保证金、流动性和回撤限制。</p>}
        {open && !!data.portfolio.issues.length && <p>组合风险待核对 · {data.portfolio.issues[0]}</p>}
        <small>研究规则 · 不自动调整风险限额、不占用预算、不下单。</small>
      </section>
      {!open && <>
        {m.day && <section><h2>市场背景</h2>
          <p>低波动研究 · 下穿 20 或 16 时，比较减仓偿债与现金储备。</p>
          <p>高波动研究 · VIX ≥ 30 时，分批加仓能否改善回撤后的收益？尚未验证，不能据此判断见底。</p>
          <p>5 日变化 {pct(m.changes[1])} · 20 日变化 {pct(m.changes[2])}</p>
          <div className="w-grid">{[1,3,5].map((y,i)=><div key={y}><small>{y} 年百分位</small><strong>{pct(m.ranks[i])}</strong></div>)}</div>
          <p>SPY 相对 MA200 {pct(m.ma)} · 距 5 年收盘高点 {pct(m.recent_drawdown)}</p>
          <p>距本机历史收盘高点 {pct(m.drawdown)} · {m.peak_start} 起，缺 {m.peak_gaps} 个交易日</p>
          <details><summary>数据覆盖与来源 · {m.start} 至 {m.day}</summary>
            {[m.vix,m.spy].map((c,i)=><p key={i}>{i?"SPY":"VIX"} · {c.count}/{m.sessions} · 最新 {c.latest??"—"} · {c.sources.join("、")||"—"}
              {!!c.gaps.length && " · 近期缺口 "+c.gaps.slice(-5).join("、")}</p>)}
            <p>VIX 本机可用时间 {m.current.available??"缓存未记录"} · {m.rule} · 每年按 252 个交易日，含当日。</p>
          </details>
        </section>}
        <Scenario data={data} key={data.revision}/>
      </>}
    </>}
  </div>;
}
