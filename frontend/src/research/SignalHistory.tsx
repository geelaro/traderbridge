import { useState } from "react";
import { useApiResource } from "../api";
import { money, number, shortDate } from "../format";
import type { ConfigurationResponse } from "../types";
import { Metrics, Records } from "../components/Records";
import { ErrorBlock, LoadingBlock, SectionHeader } from "../components/Shared";

const actions:Record<string,string> = {open_long:"做多",open_short:"做空",close_long:"多头平仓",close_short:"空头平仓",
  legacy_buy:"旧版买入",legacy_sell:"旧版卖出",hold:"观望"};
type History = {
  event_count:number; symbol_count:number; open_count:number; close_count:number;
  items:Array<{symbol:string; strategy:string; bar_date:string; action:string; action_label:string; price:number|null; atr:number|null;
    first_seen:string; last_confirmed:string; confirmations:number; indicators:Record<string,unknown>}>;
};

export default function SignalHistory({refreshKey,onRetry}:{refreshKey:number;onRetry:()=>void}) {
  const [days,setDays] = useState("30");
  const [symbol,setSymbol] = useState("");
  const [action,setAction] = useState("");
  const [strategy,setStrategy] = useState("");
  const config = useApiResource<ConfigurationResponse>("/api/v1/config",refreshKey);
  const params = new URLSearchParams({days,limit:"1000",only_active:String(!action)});
  if (symbol) params.set("symbol",symbol);
  if (action && action !== "all") params.set("action",action);
  if (strategy) params.set("strategy",strategy);
  const {data,loading,error} = useApiResource<History>("/api/v1/history/signals?"+params,refreshKey);
  return <>
    <SectionHeader title="历史信号" subtitle="按扫描日期查询 · 同一策略、K 线和动作合并确认" />
    <div className="research-form">
      <label>标的<input type="search" maxLength={20} placeholder="全部标的" value={symbol}
        onChange={e=>setSymbol(e.target.value.toUpperCase().replace(/[^A-Z0-9^._-]/g,""))}/></label>
      <label>策略<select value={strategy} onChange={e=>setStrategy(e.target.value)}>
        <option value="">全部策略</option>{config.data?.strategy_names.map(name=><option key={name}>{name}</option>)}</select></label>
      <label>时间窗<select value={days} onChange={e=>setDays(e.target.value)}>
        {[7,30,90,180,365].map(n=><option key={n} value={n}>近 {n} 天</option>)}</select></label>
      <label>动作<select value={action} onChange={e=>setAction(e.target.value)}>
        <option value="">全部动作</option><option value="all">全部含观望</option>
        {Object.entries(actions).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
    </div>
    {config.error && <ErrorBlock message={config.error} onRetry={onRetry}/>}
    {loading ? <LoadingBlock/> : !data ? <ErrorBlock message={error ?? "信号记录不可用"} onRetry={onRetry}/> : <>
      <Metrics items={{信号事件:data.event_count,标的数:data.symbol_count,开仓:data.open_count,平仓:data.close_count,
        未归类为开平仓:data.event_count-data.open_count-data.close_count}}/>
      {data.items.length < data.event_count && <p className="inline-warning">仅列出最近 {data.items.length} 条，统计包含全部匹配事件。</p>}
      <Records headers={["标的","动作","K 线日期","价格","ATR","策略","首次扫描","最近确认","确认天数","指标"]}
        empty="当前条件下无信号记录" rows={data.items} renderRow={row=>[row.symbol,actions[row.action] ?? row.action_label,
          shortDate(row.bar_date),money(row.price,row.symbol),number(row.atr,2),row.strategy,shortDate(row.first_seen),
          shortDate(row.last_confirmed),row.confirmations,Object.keys(row.indicators).length ?
            <details><summary>查看</summary><pre>{JSON.stringify(row.indicators,null,2)}</pre></details> : "—"]} />
    </>}
  </>;
}
