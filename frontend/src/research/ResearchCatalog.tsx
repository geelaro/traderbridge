import { SymbolButton } from "../components/SymbolDrawer";
import { memo, useMemo, useState } from "react";
import { ChevronDown, ExternalLink, Search } from "lucide-react";
import { useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import "./catalog.css";

const groups = {fixed:"固定观察", tracking:"持续关注", benchmark:"市场基准"};
const statuses = {local:"本地目录", verified:"已核验", pending:"待核验", expired:"待复核", conflict:"身份冲突"};
type Item = {
  asset_id:string; symbol:string; group:keyof typeof groups; kind:"stock"|"etf";
  name:string|null; listed:boolean; status:keyof typeof statuses; exchange:string|null;
  cusip:string|null; url:string|null; source:string|null; checked:string|null; valid_until:string|null;
};
type Catalog = {as_of:string; rows:Item[]};

const Entry = memo(function Entry({item,date}:{item:Item;date:string}) {
  const [expanded,setExpanded]=useState(false);
  const verified = item.status==="verified";
  return <details className="catalog-entry" onToggle={e=>setExpanded(e.currentTarget.open)}>
    <summary>
      <SymbolButton symbol={item.symbol} name={item.name ?? undefined} lookup date={date}/>
      <span className="catalog-name">{item.name ?? "基金身份待确认"}</span>
      <span>{groups[item.group]}</span>
      <span className={"catalog-state "+item.status}>{item.kind==="etf"?"ETF · "+statuses[item.status]:"股票"}</span>
      <span>{item.listed?"已列入":"未列入"}</span>
      <ChevronDown size={16} aria-hidden/>
    </summary>
    {expanded && <div className="catalog-info">
      <div><small>内部资产标识</small>{item.asset_id}</div>
      {verified && item.url ? <>
        <div><small>交易所</small>{item.exchange}</div>
        <div><small>CUSIP</small><b>{item.cusip}</b></div>
        <div><small>核验日 / 本地有效期至</small>{item.checked} / {item.valid_until}</div>
        <div><small>发行方资料</small><a href={item.url} target="_blank" rel="noopener noreferrer">
          {item.source} <ExternalLink size={13} aria-hidden/></a></div>
      </> : <p>{item.kind==="stock"?"股票使用本地资产目录，未做基金身份核验。":
        item.status==="conflict"?"存在标识冲突，暂停使用基金身份。":
        item.status==="expired"?"已超过本地复核期限，请更新发行方资料。":"该日期没有完整核验记录，保留研究简称。"}</p>}
    </div>}
  </details>;
});

export default function ResearchCatalog({targetDate,refreshKey,onRetry}:{
  targetDate:string;refreshKey:number;onRetry:()=>void;
}) {
  const [query,search]=useState(()=>new URLSearchParams(location.search).get("symbol") ?? "");
  const [filter,select]=useState("all");
  const {data,error,loading}=useApiResource<Catalog>("/api/v1/research/catalog?date="+encodeURIComponent(targetDate),refreshKey);
  const index=useMemo(()=>{
    const counts:Record<string,number>={};
    let funds=0, verified=0;
    const entries=data?.rows.map(item=>{
      counts[item.group]=(counts[item.group]??0)+1;
      if (item.kind==="etf") {
        funds++;
        if (item.status==="verified") verified++;
      }
      const text=[item.symbol,item.name,item.cusip,item.exchange,item.source,item.asset_id].join(" ").toLowerCase();
      return {item,text};
    }) ?? [];
    return {counts,funds,verified,entries};
  },[data]);
  if(error) return <ErrorBlock message={error} onRetry={onRetry}/>;
  if(loading || !data || data.as_of!==targetDate) return <LoadingBlock rows={6}/>;
  const term=query.trim().toLowerCase();
  const visible=index.entries.filter(({item:r,text})=>{
    const match=filter==="all" || filter===r.group || filter===r.kind ||
      (filter==="missing" && !r.listed) || (filter==="review" && r.kind==="etf" && r.status!=="verified");
    return match && text.includes(term);
  });
  return <section className="catalog" aria-label="研究对象目录">
    <div className="catalog-title"><h2>研究对象目录</h2>
      <span>ETF 已核验 {index.verified} / {index.funds}</span></div>
    <p>身份截至 {data.as_of}，核验记录按 90 天复核。观察列表显示当前配置，研究目录不会自动添加策略或持仓。</p>
    <div className="catalog-tools">
      <label><Search size={17} aria-hidden/><input type="search" value={query} aria-label="搜索研究对象"
        placeholder="代码、名称、交易所或 CUSIP" onChange={e=>search(e.target.value)}/></label>
      <select aria-label="筛选研究目录" value={filter} onChange={e=>select(e.target.value)}>
        <option value="all">全部对象 · {data.rows.length}</option>
        {Object.entries(groups).map(([k,v])=><option key={k} value={k}>{v} · {index.counts[k]??0}</option>)}
        <option value="etf">全部 ETF</option><option value="review">ETF 待处理</option>
        <option value="missing">观察列表未覆盖</option>
      </select>
      <span role="status">显示 {visible.length} 项</span>
    </div>
    <div className="catalog-head" aria-hidden><span>代码</span><span>研究对象</span><span>分组</span><span>类型与核验</span><span>观察列表</span></div>
    {visible.map(({item})=><Entry key={item.asset_id} item={item} date={targetDate}/>)}
    {!visible.length && <div className="catalog-none">没有符合条件的研究对象
      <button type="button" onClick={()=>{search("");select("all")}}>清除筛选</button></div>}
    <p>展开行可查看资产标识和核验来源。DRAM、NAND、HDD 作为产业周期跟踪，不计入以上标的。</p>
  </section>;
}
