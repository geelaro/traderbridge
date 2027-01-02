import { useConfiguration } from "../configuration";
import { followLink, navigate } from "../navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Search, X } from "lucide-react";
import { researchTitles, decisionTitles, reviewTitles } from "./researchTitles";
import "./quickSearch.css";

const rowHeight = 48;
const overscan = 8;

const views:Record<string,string> = {
  ...researchTitles, ...decisionTitles, ...reviewTitles,
  "/holdings":"真实持仓", "/":"今日概览",
  "/risk/analytics":"风险量化", "/risk/what-if":"What-If",
  "/risk/report":"综合报告",
};

export default function QuickSearch({links,suffix}: {
  links: {path:string;title:string}[]; suffix:string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [viewport, setViewport] = useState(window.innerHeight);
  const [open,setOpen] = useState(false);
  const [query,setQuery] = useState("");
  const [first, setFirst] = useState(0);
  const [index,focus] = useState(0);
  const {data,loading,error} = useConfiguration(open);
  function show() {
    setViewport(window.innerHeight);
    setFirst(0);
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
  const options = useMemo(() => {
    if (!open) return [];
    const pages = new Map(links.map(({path,title})=>[path,title]));
    const aliases = new Map(pages);
    aliases.set("/wealth", "资产总览 财富总览 VIX 逆周期仓位");
    aliases.set("/research/reviews", "认知复盘");
    aliases.set("/performance", "盈亏分析");
    for (const [path,title] of Object.entries(views)) pages.set(path,title);
    const items = [...pages].map(([path,title])=>({
      title, detail:"页面", href:path+suffix,
      text:(title+" "+(aliases.get(path) ?? "")+" "+path+" "+(path==="/settings"?"自选股 观察列表":"")).toLowerCase(),
    }));
    for (const item of data?.watchlist ?? []) {
      const params = new URLSearchParams(suffix);
      params.set("symbol",item.symbol);
      items.push({title:item.symbol+" · "+item.name, detail:"研究目录",
        href:"/research/catalog?"+params, text:(item.symbol+" "+item.name).toLowerCase()});
    }
    return items;
  }, [open, links, data, suffix]);
  const results = useMemo(() => term ? options.filter(item => item.text.includes(term)) : options, [options, term]);
  const active = Math.min(index, results.length-1);
  useEffect(() => {
    if (!open) return;
    const resize = () => setViewport(window.innerHeight);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, [open]);
  const start = Math.max(0, first - overscan);
  const end = Math.min(results.length, first + Math.ceil(viewport / 2 / rowHeight) + overscan);
  const indices = Array.from({length: Math.max(0, end - start)}, (_, i) => start + i);
  // Keep aria-activedescendant mounted even after scrolling with the mouse.
  if (active >= 0 && !indices.includes(active)) indices.push(active);
  useEffect(()=>{
    if (open) dialog.current?.querySelector("[aria-selected=true]")?.scrollIntoView({block:"nearest"});
  },[open,active,query]);
  return <>
    <button className="quick-trigger" aria-label="搜索标的或页面" aria-haspopup="dialog" onClick={show}>
      <Search size={16}/><span>搜索标的或页面</span><kbd>{navigator.platform.includes("Mac")?"⌘":"Ctrl"} K</kbd>
    </button>
    <dialog className="quick-search" ref={dialog} aria-label="全局搜索" onClose={e=>{if(!e.currentTarget.open) setOpen(false);}}
      onClick={e=>{if(e.target===e.currentTarget) dialog.current?.close();}}>
      <div>
        <div className="quick-input">
          <Search size={18}/>
          <input role="combobox" aria-expanded="true" aria-controls="quick-options"
            aria-activedescendant={active>=0?"quick-"+active:undefined}
            aria-label="输入代码、名称或页面" placeholder="输入代码、名称或页面" value={query}
            onChange={e=>{setQuery(e.target.value);setFirst(0);focus(0);}}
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
        <div id="quick-options" role="listbox" aria-label="搜索结果"
          onScroll={e=>setFirst(Math.floor(e.currentTarget.scrollTop / rowHeight))}>
          <div role="presentation" style={{position:"relative", height:results.length * rowHeight}}>
            {indices.map(i=>{
              const {href,title,detail}=results[i];
              return <a onClick={followLink} key={href} href={href} role="option" tabIndex={-1}
                style={{top:i*rowHeight, height:rowHeight}} aria-posinset={i+1} aria-setsize={results.length}
                id={"quick-"+i} aria-selected={i===active} title={title}>
                <span>{title}</span><small>{detail}</small><ArrowUpRight size={14}/>
              </a>;
            })}
          </div>
        </div>
        {(loading || error || !results.length) && <p role="status">
          {loading ? "正在读取观察列表…" : error ? "观察列表暂不可用，可搜索页面" : "没有匹配的标的或页面"}
        </p>}
      </div>
    </dialog>
  </>;
}
