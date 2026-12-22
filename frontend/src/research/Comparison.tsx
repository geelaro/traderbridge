import { useState } from "react";
import { useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";

const periods = {short:"短线", medium:"中期", core:"长期核心"};
const statuses:Record<string,string> = {
  approved:"人工批准", invalid:"失效", pending:"待确认", watch:"观察", defer:"暂缓", reject:"否决",
};
const results = {pass:"通过", fail:"未通过", missing:"待补证"};
type Gate = {result:keyof typeof results; note:string} | null;
type Row = {
  symbol:string; horizon:keyof typeof periods; version:number; due:string; as_of:string;
  priority:string; reason:string; effective:string; expires:string|null; edge:Gate; reward:Gate;
  ratio:string|null; ratio_issue:string|null; price_pct:string|null; shared:string[]; labels:string[];
};
type Board = {
  cutoff:string; base:string|null; day:string|null; issues:string[]; budget_version:number; wealth_version:number;
  rows:Row[]; limits:{name:string;current:string;pending:string;left:string}[];
};

function gate(value:Gate) {
  return value ? results[value.result]+" · "+value.note : "当前版本待评估";
}

export default function Comparison({revision,onRefresh}:{revision:number;onRefresh:()=>void}) {
  const [retry, refresh] = useState(0);
  const [shared, filter] = useState(false);
  const {data,loading,error} = useApiResource<Board>("/api/v1/accounts/decisions/comparison",revision+retry);
  const reload = ()=>refresh(n=>n+1);
  if (loading) return <LoadingBlock/>;
  if (!data) return <ErrorBlock message={error ?? "无法读取比较结果"} onRetry={reload}/>;
  const rows = data.rows.filter(r=>!shared || r.shared.length);
  return <section className="opp-compare" aria-label="跨期限机会比较">
    <div className="ev-heading">
      <h3>复核顺序 · {rows.length} 项</h3>
      <div className="ev-actions">
        <button aria-pressed={shared} onClick={()=>filter(!shared)}>仅看共同敞口</button>
        <button onClick={onRefresh}>刷新比较</button>
      </div>
    </div>
    <p>先复核失效决策，再跟踪已批准机会、补证和评估。同级按到期日排序，批准有效期较短时取较早日期。排序不授予执行权限。</p>
    <small>截至 {data.cutoff.slice(0,19).replace("T"," ")} 新加坡时间 · 估值 {data.day ?? "缺失"} · 财富 V{data.wealth_version} · 预算 V{data.budget_version}</small>
    {!!data.issues.length && <p className="decision-warning">{data.issues.join("；")}</p>}
    {data.rows.length>0 && <p>收益风险比为乐观上涨空间除以悲观下跌空间，不含股息和费用。价格收益未年化。</p>}
    {!rows.length && <p className="ev-empty">{shared ? "没有已识别的共同敞口" : "暂无可比较机会"}</p>}
    {rows.map(r=><details key={r.symbol+":"+r.horizon}>
      <summary>
        <span><b>{r.symbol}</b> · {periods[r.horizon]} V{r.version}</span>
        <span className={r.effective==="invalid" ? "decision-warning" : ""}>{r.priority} · {statuses[r.effective]}</span>
        <span>预期价格收益 {r.price_pct===null ? "待估算" : r.price_pct+"%"}</span>
        <span>收益风险比 {r.ratio===null ? "待核对" : r.ratio+" 倍"}</span>
        <span className="compare-edge">预期差 · {gate(r.edge)}</span>
        <span className="compare-tags">{r.shared.join("、") || "未识别共同敞口"}</span>
      </summary>
      <p>{r.as_of} 至 {r.due}{r.effective==="approved" && " · 批准截至 "+r.expires}</p>
      <p className={r.effective==="invalid" ? "decision-warning" : ""}>{r.reason}</p>
      <div className="opp-line"><strong>市场预期差</strong><span>{gate(r.edge)}</span></div>
      <div className="opp-line"><strong>风险收益</strong><span>{gate(r.reward)} {r.ratio_issue!==r.reason && r.ratio_issue}</span></div>
      <div className="opp-line"><strong>共同敞口</strong><span>{r.shared.join("、") || "未识别"}
        {r.labels.length===1 && " · 行业及因子未分类"}</span></div>
    </details>)}
    {!!data.rows.length && <>
      <h4>组合共同敞口 · {data.base ?? "币种待核对"}</h4>
      <p>按持仓和在途预算分类。同一标的跨期限只统计一次金额。各行可能重叠，请勿相加。</p>
      {!data.limits.length && <p>暂无可核对的共同限额，缺失分类不代表零风险。</p>}
      {data.limits.map(l=><div className="opp-result" key={l.name}>
        <b>{l.name}</b><span>持有 {l.current}</span><span>在途 {l.pending}</span><span>剩余额度 {l.left}</span>
      </div>)}
    </>}
  </section>;
}
