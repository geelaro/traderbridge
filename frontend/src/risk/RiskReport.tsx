import { Download, Printer } from "lucide-react";
import ConfirmAction from "../components/ConfirmAction";
import { useApiResource } from "../api";
import { shortDate } from "../format";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader } from "../components/Shared";
import type { ViewProps } from "../components/AnalysisView";

type Report = {
  markdown: string;
  send_token: string;
  as_of:string; watchlist_size:number;
  sections:Array<{
    title:string; summary:string; warnings:string[];
    metrics:Record<string,string|number|null>;
    tables:Array<{title:string; rows:string[]}>;
  }>;
};

function title(value:string) {
  return value.replace(/^[^\p{L}\p{N}]+/u,"");
}

export default function RiskReport({refreshKey,onRetry}:ViewProps) {
  const {data,loading,error} = useApiResource<Report>("/api/v1/risk-report",refreshKey);
  if (loading) return <LoadingBlock rows={6}/>;
  if (!data) return <ErrorBlock message={error ?? "报告不可用"} onRetry={onRetry}/>;
  if (!data.sections.length) return <EmptyState title="暂无报告章节"/>;
  return <article className="risk-report">
    <SectionHeader title="综合风险报告" subtitle={shortDate(data.as_of)+" · 观察列表 "+data.watchlist_size+" 个标的"}>
      {data.markdown && <a className="secondary-button" download={`risk-${data.as_of}.md`}
        href={"data:text/markdown;charset=utf-8,"+encodeURIComponent(data.markdown)}><Download size={15}/>Markdown</a>}
      <button className="secondary-button" onClick={()=>window.print()}><Printer size={15}/>打印</button>
      {data.send_token && <ConfirmAction key={data.send_token} send token={data.send_token} day={data.as_of}/>}
    </SectionHeader>
    <p className="inline-warning">风险分析采用等权组合，未实现盈亏基于策略持仓，非账户报表。</p>
    <nav className="report-index" aria-label="报告目录">
      {data.sections.map((s,i)=><a key={i} href={"#section-"+i}>{i+1}. {title(s.title).split(" (")[0]}</a>)}
    </nav>
    {data.sections.map((s,i)=><section className="workspace-section" id={"section-"+i} key={i}>
      <SectionHeader title={title(s.title)}/>
      <p>{s.summary.split("**").map((text,j)=>j%2 ? <strong key={j}>{text}</strong> : text)}</p>
      {s.warnings.map((warning,j)=><p key={j} className="inline-warning">{warning}</p>)}
      <div className="research-indicators">{Object.entries(s.metrics).map(([label,value])=>
        <div key={label}><span>{label}</span><strong>{value ?? "—"}</strong></div>)}</div>
      {s.tables.map((table,j)=><div key={j}><h3>{table.title}</h3>
        <ul>{table.rows.map((row,k)=><li key={k}>{row}</li>)}</ul></div>)}
    </section>)}
  </article>;
}
