import { useLayoutEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ArrowUpRight, ShieldAlert, X } from "lucide-react";
import { useApiResource } from "../api";
import { isIndicatorOnly, money, percent, positionActionText, shortDate, signedTone } from "../format";
import type { PositionItem, PositionsResponse } from "../types";
import { ErrorBlock, LoadingBlock, SentimentTag, ToneValue } from "./Shared";
import "./symbol.css";

type Props = {
  symbol: string;
  name?: string;
  item?: PositionItem;
  date?: string;
  children?: ReactNode;
  lookup?: boolean;
};

export function SymbolButton(props: Props) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className="symbol-link" aria-haspopup="dialog"
      aria-label={"查看标的详情 "+props.symbol} onClick={()=>setOpen(true)}>
      {props.symbol}<ArrowUpRight size={13} aria-hidden/>
    </button>
    {open && <SymbolDrawer {...props} onClose={()=>setOpen(false)}/>}
  </>;
}

export function SymbolDrawer({symbol,name,item,date,lookup,children,onClose}: Props & {onClose:()=>void}) {
  const ref = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [retry, setRetry] = useState(0);
  const {data,loading,error} = useApiResource<PositionsResponse>(
    lookup && date ? "/api/v1/position-watch?date="+encodeURIComponent(date) : null, retry);
  const position = item ?? (data?.target_date === date ? data?.items.find(p=>p.symbol===symbol) : undefined);
  useLayoutEffect(()=>{
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  const query = new URLSearchParams({symbol, ...(date ? {date} : {})});
  return createPortal(<dialog className="symbol-drawer" ref={ref} aria-labelledby={title}
    onCancel={onClose} onClick={e=>{if(e.target===e.currentTarget) onClose();}}>
    <div>
      <div className="drawer-header">
        <div><h2 id={title}>{symbol}</h2><p>{name || "标的详情"}{date && " · "+date}</p></div>
        <button type="button" className="icon-button" aria-label="关闭详情" onClick={onClose}><X size={18}/></button>
      </div>
      <div className="drawer-content">
        {children}
        <h3>策略持仓</h3>
        {loading ? <LoadingBlock rows={3}/> : error ? <ErrorBlock message={error} onRetry={()=>setRetry(n=>n+1)}/> :
          position ? <Strategy item={position}/> : <p>暂无该标的的策略数据</p>}
        {!lookup && <a href={"/research/catalog?"+query}>在研究目录中查看 <ArrowUpRight size={14}/></a>}
      </div>
    </div>
  </dialog>, document.body);
}

function Strategy({item}: {item:PositionItem}) {
  return <>
    <p>{item.strategy} · {item.status}</p>
      <div className="drawer-lead"><span>{item.direction === "LONG" ? "多头" : item.direction === "SHORT" ? "空头" : item.direction === "FLAT" ? "空仓" : "数据不足"}</span><span>行情截至 {shortDate(item.price_as_of)}</span>{isIndicatorOnly(item.symbol) && <span className="indicator-tag">大盘指标</span>}</div>
      {item.near_stop && <div className="inline-warning danger"><ShieldAlert size={16} aria-hidden="true" />临近参考止损位</div>}
      <div className="detail-metrics">
        <div><span>当前价</span><strong>{money(item.current_price, item.symbol)}</strong></div>
        <div><span>入场价</span><strong>{money(item.entry_price, item.symbol)}</strong></div>
        <div><span>浮动收益</span><strong><ToneValue tone={signedTone(item.pnl_pct)}>{percent(item.pnl_pct, 2, true)}</ToneValue></strong></div>
        <div><span>距离止损</span><strong>{percent(item.distance_pct, 2)}</strong></div>
      </div>
      <div className="detail-section">
        <h3>仓位状态</h3>
        <div className="indicator-list">
          <div><span>参考止损</span><strong>{money(item.stop_price, item.symbol)}</strong></div>
          <div><span>入场日期</span><strong>{shortDate(item.entry_date)}</strong></div>
          <div><span>持仓天数</span><strong>{item.days_held ?? "—"}</strong></div>
          <div><span>策略动作</span><strong>{positionActionText(item.action)}</strong></div>
        </div>
      </div>
      <div className="detail-section"><h3>个股情绪</h3><div className="detail-inline"><SentimentTag sentiment={item.sentiment} /><span>截至 {shortDate(item.sentiment?.as_of)}</span></div></div>
  </>;
}
