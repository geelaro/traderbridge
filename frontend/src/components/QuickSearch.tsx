import { followLink, navigate } from "../navigation";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Search, X } from "lucide-react";
import { useApiResource } from "../api";
import type { ConfigurationResponse } from "../types";
import { researchTitles } from "./researchTitles";
import "./quickSearch.css";

const views:Record<string,string> = {
  ...researchTitles,
  "/risk/analytics":"风险量化", "/risk/what-if":"What-If",
  "/performance/decisions":"决策复盘", "/performance/operations":"运行记录",
};

export default function QuickSearch({links,suffix}: {
  links: {path:string;title:string}[]; suffix:string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open,setOpen] = useState(false);
  const [query,setQuery] = useState("");
  const [index,focus] = useState(0);
  const {data,loading,error} = useApiResource<ConfigurationResponse>(open ? "/api/v1/config" : null,0);
  function show() {
    setQuery("");
    focus(0);
    setOpen(true);
    dialog.current?.showModal();
  }
  useEffect(()=>{
    function shortcut(e: KeyboardEvent) {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "k" || e.isComposing || e.altKey) return;
      if (document.querySelector('dialog[open], [aria-modal="true"]')) return;
      e.preventDefault();
      show();
    }
    document.addEventListener("keydown",shortcut);
    return ()=>document.removeEventListener("keydown",shortcut);
  },[]);
  const term = query.trim().toLowerCase();
  const pages = new Map(links.map(({path,title})=>[path,title]));
  for (const [path,title] of Object.entries(views)) pages.set(path,title);
  const results = [...pages].filter(([path,title])=>
    (title+" "+path+" "+(path==="/settings"?"自选股 观察列表":"")).toLowerCase().includes(term)
  ).map(([path,title])=>({title,detail:"页面",href:path+suffix}));
  for (const item of data?.watchlist ?? []) {
    if (!(item.symbol+" "+item.name).toLowerCase().includes(term)) continue;
    const params = new URLSearchParams(suffix);
    params.set("symbol",item.symbol);
    results.push({title:item.symbol+" · "+item.name,detail:"研究目录",href:"/research/catalog?"+params});
  }
  const active = Math.min(index, results.length-1);
  useEffect(()=>{
    if (open) dialog.current?.querySelector("[aria-selected=true]")?.scrollIntoView({block:"nearest"});
  },[open,active,query]);
  return <>
    <button className="quick-trigger" aria-label="搜索标的或页面" aria-haspopup="dialog" onClick={show}>
      <Search size={16}/><span>搜索标的或页面</span><kbd>{navigator.platform.includes("Mac")?"⌘":"Ctrl"} K</kbd>
    </button>
    <dialog className="quick-search" ref={dialog} aria-label="全局搜索" onClose={()=>setOpen(false)}
      onClick={e=>{if(e.target===e.currentTarget) dialog.current?.close();}}>
      <div>
        <div className="quick-input">
          <Search size={18}/>
          <input role="combobox" aria-expanded="true" aria-controls="quick-options"
            aria-activedescendant={active>=0?"quick-"+active:undefined}
            aria-label="输入代码、名称或页面" placeholder="输入代码、名称或页面" value={query}
            onChange={e=>{setQuery(e.target.value);focus(0);}}
            onKeyDown={e=>{
              if (e.nativeEvent.isComposing || !results.length) return;
              if (e.key==="Enter") navigate(results[active].href);
              if (e.key==="ArrowDown" || e.key==="ArrowUp") {
                e.preventDefault();
                focus((active+(e.key==="ArrowDown"?1:-1)+results.length)%results.length);
              }
            }}/>
          <button aria-label="关闭搜索" onClick={()=>dialog.current?.close()}><X size={18}/></button>
        </div>
        <div id="quick-options" role="listbox" aria-label="搜索结果">
          {results.map(({href,title,detail},i)=><a onClick={followLink} key={href} href={href} role="option" tabIndex={-1}
            id={"quick-"+i} aria-selected={i===active}><span>{title}</span><small>{detail}</small><ArrowUpRight size={14}/></a>)}
        </div>
        {(loading || error || !results.length) && <p role="status">
          {loading ? "正在读取观察列表…" : error ? "观察列表暂不可用，可搜索页面" : "没有匹配的标的或页面"}
        </p>}
      </div>
    </dialog>
  </>;
}
