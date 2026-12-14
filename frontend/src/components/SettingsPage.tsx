import { useState } from "react";
import { Search } from "lucide-react";
import { useApiResource } from "../api";
import type { ConfigurationResponse } from "../types";
import { Records } from "./Records";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader } from "./Shared";

type Config = ConfigurationResponse & {
  settings: Record<string, Record<string,unknown>>;
  strategy_params: Record<string, Record<string,unknown>>;
};
const names:Record<string,string> = { scanner:"扫描周期", orphan:"观察列表外持仓", market_state:"市场状态", risk:"风险限制", alerts:"告警阈值" };

function Parameters({ values }: { values: Record<string,unknown> }) {
  return <div className="research-indicators">{Object.entries(values).map(([key,value])=>
    <div key={key}><span>{key}</span><strong>{typeof value === "boolean" ? value ? "开启":"关闭" :
      typeof value === "object" ? JSON.stringify(value) : String(value)}</strong></div>)}</div>;
}

export default function SettingsPage({refreshKey,onRetry}:{refreshKey:number;onRetry:()=>void}) {
  const [query,setQuery] = useState("");
  const [selected,setSelected] = useState("");
  const {data,loading,error} = useApiResource<Config>("/api/v1/config",refreshKey);
  const rows = data?.watchlist.filter(item=>[item.symbol,item.name,item.active,...(item.monitor ?? [])]
    .join(" ").toLowerCase().includes(query.trim().toLowerCase())) ?? [];
  const strategy = data?.strategy_names.includes(selected) ? selected : data?.strategy_names[0] ?? "";
  return <main className="main-content">
    <div className="page-title-row"><h1>设置</h1><span className="page-date">当前配置 · 只读</span></div>
    {loading ? <LoadingBlock /> : !data ? <ErrorBlock message={error ?? "配置不可用"} onRetry={onRetry}/> : <>
      <SectionHeader title="观察列表" subtitle={rows.length+" / "+data.watchlist.length}>
        <label className="search-field"><Search size={15}/><input type="search" aria-label="搜索观察列表" placeholder="标的、名称或策略" value={query} onChange={e=>setQuery(e.target.value)}/></label>
      </SectionHeader>
      <Records key={query} headers={["标的","名称","主策略","监控策略"]} rows={rows.map(item=>[item.symbol,item.name,item.active,item.monitor?.join(" · ") || "—"])} />
      <section className="workspace-section">
        <SectionHeader title="策略参数">
          <select className="episode-select" aria-label="查看策略参数" value={strategy} onChange={e=>setSelected(e.target.value)}>
            {data.strategy_names.map(name=><option key={name}>{name}</option>)}
          </select>
        </SectionHeader>
        {Object.keys(data.strategy_params[strategy] ?? {}).length ? <Parameters values={data.strategy_params[strategy]} /> :
          <div className="signal-empty"><EmptyState title="未配置覆盖参数"/></div>}
      </section>
      <section className="workspace-section">
        <SectionHeader title="运行配置" />
        {Object.entries(data.settings).map(([key,values])=><details key={key} className="research-disclosure">
          <summary>{names[key] ?? key}</summary><Parameters values={values}/>
        </details>)}
      </section>
    </>}
  </main>;
}
