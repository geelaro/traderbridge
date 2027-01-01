import { useConfiguration, type Config } from "../configuration";
import Sparkline from "./Sparkline";
import BriefingSync from "./BriefingSync";
import R18Collection from "./R18Collection";
import { useEffect, useRef, useState } from "react";
import { Pencil, Plus, Save, Search, Trash2, X } from "lucide-react";
import { submitLocal, useApiResource } from "../api";
import { Records } from "../components/Records";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader } from "../components/Shared";

const names:Record<string,string> = { scanner:"扫描周期", orphan:"观察列表外持仓", market_state:"市场状态", risk:"风险限制", alerts:"告警阈值" };

function Parameters({ values }: { values: Record<string,unknown> }) {
  return <div className="research-indicators">{Object.entries(values).map(([key,value])=>
    <div key={key}><span>{key}</span><strong>{typeof value === "boolean" ? value ? "开启":"关闭" :
      typeof value === "object" ? JSON.stringify(value) : String(value)}</strong></div>)}</div>;
}

type Entry = Config["watchlist"][number];

function WatchEditor({config, entry, close}: {
  config: Config; entry: Entry | null; close: (saved?: boolean) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [active,setActive] = useState(entry?.active ?? config.strategy_names[0]);
  const [monitor,setMonitor] = useState(entry?.monitor ?? []);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  useEffect(() => { ref.current?.showModal(); }, []);
  async function save(values: object) {
    setBusy(true);
    try {
      await submitLocal("config/watchlist", {revision:config.revision,original:entry?.symbol ?? "",...values});
      close(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败");
      setBusy(false);
    }
  }
  return <dialog className="watch-editor" ref={ref} aria-labelledby="watch-title"
    onCancel={e=>{e.preventDefault(); if(!busy) close();}}>
    <form onSubmit={e=>{
      e.preventDefault();
      const fields = new FormData(e.currentTarget);
      save({operation:entry?"edit":"add",symbol:fields.get("symbol"),name:fields.get("name"),active,monitor});
    }}>
      <header><h2 id="watch-title">{entry?"编辑标的":"新增标的"}</h2>
        <button className="icon-button" type="button" aria-label="关闭" disabled={busy} onClick={()=>close()}><X size={18}/></button>
      </header>
      <label>代码<input name="symbol" required maxLength={32} defaultValue={entry?.symbol}/></label>
      <label>名称<input name="name" maxLength={100} defaultValue={entry?.name}/></label>
      <label>主策略<select value={active} onChange={e=>{setActive(e.target.value);setMonitor(monitor.filter(m=>m!==e.target.value));}}>
        {config.strategy_names.map(s=><option key={s}>{s}</option>)}
      </select></label>
      <fieldset><legend>监控策略</legend>
        {config.strategy_names.filter(s=>s!==active).map(s=><label key={s}>
          <input type="checkbox" checked={monitor.includes(s)} onChange={e=>setMonitor(e.target.checked?[...monitor,s]:monitor.filter(m=>m!==s))}/>{s}
        </label>)}
      </fieldset>
      {error && <div role="alert" className="tone-text-red">{error}</div>}
      <footer>{entry && <button type="button" className="secondary-button" disabled={busy} onClick={()=>{
        if(window.confirm("确认从观察列表删除 "+entry.symbol+"？")) save({operation:"delete"});
      }}><Trash2 size={15}/>删除</button>}
        <button type="submit" className="primary-button" disabled={busy}><Save size={15}/>保存</button>
      </footer>
    </form>
  </dialog>;
}

export default function SettingsPage({refreshKey,onRetry}:{refreshKey:number;onRetry:()=>void}) {
  const [editing, setEditing] = useState<Entry | null | undefined>();
  const [query,setQuery] = useState("");
  const [tab,setTab] = useState("list");
  const [selected,setSelected] = useState("");
  const {data,loading,error} = useConfiguration();
  const trends = useApiResource<Record<string,[string,number][]>>("/api/v1/config/watchlist/trends",refreshKey);
  const term = query.trim().toLowerCase();
  const rows = !term ? data?.watchlist ?? [] : data?.watchlist.filter(item =>
    [item.symbol,item.name,item.active,...(item.monitor ?? [])].join(" ").toLowerCase().includes(term)) ?? [];
  const strategy = data?.strategy_names.includes(selected) ? selected : data?.strategy_names[0] ?? "";
  return <main className="main-content">
    <div className="page-title-row"><h1>设置</h1>
      {tab==="list" && <button className="primary-button" disabled={!data?.revision || loading} onClick={()=>setEditing(null)}><Plus size={16}/>新增标的</button>}
    </div>
    <nav className="sync-nav" aria-label="设置分类">
      <button aria-pressed={tab==="list"} onClick={()=>setTab("list")}>观察列表与策略</button>
      <button aria-pressed={tab==="sync"} onClick={()=>setTab("sync")}>简报同步</button>
      <button aria-pressed={tab==="r18"} onClick={()=>setTab("r18")}>R18 前瞻采集</button>
    </nav>
    {tab==="r18" ? <R18Collection key={refreshKey}/> : tab==="sync" ? <BriefingSync/> : loading ? <LoadingBlock /> : !data ? <ErrorBlock message={error ?? "配置不可用"} onRetry={onRetry}/> : <>
      <SectionHeader title="观察列表" subtitle={rows.length+" / "+data.watchlist.length}>
        <label className="search-field"><Search size={15}/><input type="search" aria-label="搜索观察列表" placeholder="标的、名称或策略" value={query} onChange={e=>setQuery(e.target.value)}/></label>
      </SectionHeader>
      {trends.error && <p role="status">本地走势暂不可用，仍可编辑观察列表。</p>}
      <Records key={query} headers={["标的","名称","收盘走势 · 近 30 根","主策略","监控策略","操作"]} rows={rows} renderRow={item=>[item.symbol,item.name,
        trends.loading ? "读取中…" : <Sparkline series={trends.data?.[item.symbol]}/>,item.active,item.monitor?.join(" · ") || "—",
        <button className="icon-button" title={"编辑 "+item.symbol} aria-label={"编辑 "+item.symbol}
          disabled={!data.revision || Array.isArray(item.active)} onClick={()=>setEditing(item)}><Pencil size={15}/></button>]} />
      {editing !== undefined && <WatchEditor config={data} entry={editing} close={saved=>{
        setEditing(undefined);
        if(saved){setQuery("");onRetry();}
      }}/>}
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
