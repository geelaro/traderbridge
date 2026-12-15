import { useRef, useState } from "react";
import { money, number, percent, shortDate } from "../format";
import { Records } from "../components/Records";
import { Download, ExternalLink } from "lucide-react";
import { useApiResource } from "../api";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader } from "../components/Shared";
import type { ViewProps } from "../components/AnalysisView";

const labels = {html:"原版 HTML", pdf:"PDF 合集", zip:"单股文件包"};
type CardFile = {format:keyof typeof labels; name:string; available:boolean; url:string|null};

type Quote = {
  symbol: string; price_date: string | null; close: number | null;
  adjusted_pe: number | null; implied_growth_pct: number | null;
};

function Valuations({targetDate,refreshKey,onRetry,apply}: ViewProps & {apply?: (row: Quote) => void}) {
  const {data,loading,error} = useApiResource<{items: Quote[]; target_date: string}>(
    "/api/v1/decision-cards/valuations?date="+targetDate, refreshKey
  );
  if (loading) return <LoadingBlock rows={3}/>;
  if (!data) return <ErrorBlock message={error ?? "行情暂不可用"} onRetry={onRetry}/>;
  return <section className="card-quotes" aria-label="收盘价与估值">
    <Records headers={["标的","行情日期","收盘价","调整后市盈率","隐含利润年增速","测算"]}
      rows={data.items.map(row=>[
        <strong>{row.symbol}</strong>,
        row.price_date ? shortDate(row.price_date) : "暂无行情",
        money(row.close), row.adjusted_pe == null ? "—" : number(row.adjusted_pe,2)+" 倍",
        percent(row.implied_growth_pct,2),
        row.close == null ? "—" :
          <button className="secondary-button" disabled={!apply} aria-label={"带入测算 "+row.symbol}
            onClick={()=>apply?.(row)}>带入测算</button>
      ])}/>
    <p>按 {shortDate(data.target_date)} 当日或此前 14 天内的最近收盘价计算，财务数据截至 2026 年第三季度。
      默认持有 5 年，要求年回报 10%，期末市盈率 25 倍。带入时只更新对应卡片的测算股价。</p>
  </section>;
}

export default function DecisionCards(props: ViewProps) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [ready,setReady] = useState(false);
  function apply(row: Quote) {
    // The sandbox has an opaque origin. Only send public closing prices.
    frame.current?.contentWindow?.postMessage({
      type:"card-close", symbol:row.symbol, price:row.close, day:row.price_date
    }, "*");
    frame.current?.scrollIntoView({block:"start"});
  }
  const {data,loading,error} = useApiResource<{files:CardFile[]}>("/api/v1/decision-cards",0);
  if (loading) return <LoadingBlock/>;
  if (!data) return <ErrorBlock message={error ?? "决策卡不可用"} onRetry={()=>window.location.reload()}/>;
  const html = data.files.find(file=>file.format==="html" && file.available)?.url;
  return <>
    <SectionHeader title="持仓决策卡" subtitle="周线策略模拟持仓 · 2026.12.11 快照，不含 ETF 或实盘账户"/>
    <Valuations key={props.targetDate} {...props} apply={ready ? apply : undefined}/>
    <div className="card-files">
      {html && <a className="secondary-button" href={html} target="_blank" rel="noopener noreferrer"><ExternalLink size={15}/>独立查看</a>}
      {data.files.map(file=>file.available && file.url ?
        <a className="secondary-button" key={file.format} download={file.name} href={file.url}><Download size={15}/>{labels[file.format]}</a> :
        <span key={file.format} className="text-muted">{labels[file.format]} 暂缺</span>)}
    </div>
    {html ? <iframe ref={frame} onLoad={()=>setReady(true)} className="decision-frame" title="模拟持仓交互报告" sandbox="allow-scripts allow-downloads allow-modals" src={html}/> :
      <EmptyState title="交互版报告暂不可用"/>}
  </>;
}
