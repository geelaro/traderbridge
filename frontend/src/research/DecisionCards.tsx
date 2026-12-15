import { Download, ExternalLink } from "lucide-react";
import { useApiResource } from "../api";
import { EmptyState, ErrorBlock, LoadingBlock, SectionHeader } from "../components/Shared";
import type { ViewProps } from "../components/AnalysisView";

const labels = {html:"原版 HTML", pdf:"PDF 合集", zip:"单股文件包"};
type CardFile = {format:keyof typeof labels; name:string; available:boolean; url:string|null};

export default function DecisionCards({refreshKey,onRetry}: ViewProps) {
  const {data,loading,error} = useApiResource<{files:CardFile[]}>("/api/v1/decision-cards",refreshKey);
  if (loading) return <LoadingBlock/>;
  if (!data) return <ErrorBlock message={error ?? "决策卡不可用"} onRetry={onRetry}/>;
  const html = data.files.find(file=>file.format==="html" && file.available)?.url;
  return <>
    <SectionHeader title="持仓决策卡" subtitle="周线策略模拟持仓 · 不含 ETF 或实盘账户，财务数据日期见卡内"/>
    <div className="card-files">
      {html && <a className="secondary-button" href={html} target="_blank" rel="noopener noreferrer"><ExternalLink size={15}/>独立查看</a>}
      {data.files.map(file=>file.available && file.url ?
        <a className="secondary-button" key={file.format} download={file.name} href={file.url}><Download size={15}/>{labels[file.format]}</a> :
        <span key={file.format} className="text-muted">{labels[file.format]} 暂缺</span>)}
    </div>
    {html ? <iframe key={refreshKey} className="decision-frame" title="模拟持仓交互报告" sandbox="allow-scripts allow-downloads allow-modals" src={html}/> :
      <EmptyState title="交互版报告暂不可用"/>}
  </>;
}
