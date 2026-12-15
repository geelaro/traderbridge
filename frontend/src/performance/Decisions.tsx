import { useState } from "react";
import { useApiResource } from "../api";
import { number, percent } from "../format";
import { ErrorBlock, LoadingBlock, RiskBadge, SectionHeader } from "../components/Shared";
import { Metrics, Records } from "../components/Records";
import type { PageProps } from "./PerformancePage";

const kinds: Record<string,string> = { trade_buy:"买入", trade_sell:"卖出", kill_switch:"紧急停止", rebalance:"调仓", manual_override:"人工干预", signal_ignored:"忽略信号" };
type History = {
  counts: Record<string,number>;
  by_risk_light: Record<string,Record<string,number>>;
  attribution: { n_matched:number; n_unmatched:number; groups:Record<string,{win_rate:number; n:number; avg_pnl:number}> };
  items: Array<{ ts:string; decision_type:string; symbol:string|null; risk_light:string|null; reason:string|null; vix:number|null; num_positions:number|null }>;
};

export default function Decisions({ refreshKey, onRetry }:PageProps) {
  const [days,setDays] = useState("90");
  const [kind,setKind] = useState("");
  const [light,setLight] = useState("");
  const [symbol,setSymbol] = useState("");
  const params = new URLSearchParams({days,limit:"2000"});
  if (kind) params.set("decision_type",kind);
  if (light) params.set("risk_light",light);
  if (symbol) params.set("symbol",symbol);
  const { data,loading,error } = useApiResource<History>("/api/v1/history/decisions?" + params,refreshKey);
  return <>
    <SectionHeader title="决策复盘" subtitle="截至当前 · 最多显示最近 2,000 条" />
    <div className="research-form">
      <label>时间窗<select value={days} onChange={e=>setDays(e.target.value)}>
        {[7,30,90,180,365].map(n=><option key={n} value={n}>近 {n} 天</option>)}</select></label>
      <label>决策类型<select value={kind} onChange={e=>setKind(e.target.value)}>
        <option value="">全部</option>{Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      <label>风险灯<select value={light} onChange={e=>setLight(e.target.value)}>
        <option value="">全部</option><option value="green">绿灯</option><option value="yellow">黄灯</option><option value="red">红灯</option></select></label>
      <label>标的<input type="search" placeholder="全部" maxLength={20} value={symbol} onChange={e=>setSymbol(e.target.value.toUpperCase().replace(/[^A-Z0-9^._-]/g,""))} /></label>
    </div>
    {loading ? <LoadingBlock /> : !data ? <ErrorBlock message={error ?? "复盘不可用"} onRetry={onRetry} /> : <>
      <Metrics items={{决策数:data.items.length, 买入:data.counts.trade_buy ?? 0, 卖出:data.counts.trade_sell ?? 0,
        紧急停止:data.counts.kill_switch ?? 0, 已匹配:data.attribution.n_matched, 未匹配:data.attribution.n_unmatched}} />
      {!!data.items.length && <>
        <SectionHeader title="风险灯分布" subtitle="按决策匹配，买入按下一笔平仓估算" />
        <Records headers={["风险灯","决策分布","已匹配","匹配胜率","平均盈亏（原值）"]} rows={Object.entries(data.by_risk_light).map(([key,counts])=>{
          const group = data.attribution.groups[key === "unknown" ? "(unknown)" : key];
          return [<RiskBadge level={key} />,Object.entries(counts).map(([k,n])=>(kinds[k] ?? k)+" "+n).join(" · "),
            group?.n ?? 0, group ? percent(group.win_rate*100) : "—",number(group?.avg_pnl,2)];
        })} />
      </>}
      <section className="workspace-section">
        <SectionHeader title="决策明细" />
        <Records headers={["时间","类型","标的","风险灯","VIX","持仓数","原因","详情"]} empty="所选条件下无决策记录"
          rows={data.items.map(row=>[row.ts.slice(0,19).replace("T"," "),kinds[row.decision_type] ?? row.decision_type,row.symbol,
            <RiskBadge level={row.risk_light} />,number(row.vix),row.num_positions,row.reason,
            <details><summary>快照</summary><pre>{JSON.stringify(row,null,2)}</pre></details>])} />
      </section>
    </>}
  </>;
}
