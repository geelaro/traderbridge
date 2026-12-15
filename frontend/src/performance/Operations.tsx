import { useState } from "react";
import { useApiResource } from "../api";
import { percent, shortDate } from "../format";
import { ErrorBlock, ErrorsNotice, LoadingBlock, SectionHeader } from "../components/Shared";
import { Metrics, Records } from "../components/Records";
import type { PageProps, Trade } from "./PerformancePage";

type Report = {
  as_of:string; errors:string[]; splits_changed:boolean; reject_24h:number; total_24h:number;
  sectors:Record<string,string[]>; trades:Trade[];
  ops:Array<{ts:string; source:string; level:string; event:string; symbol:string|null; detail:string|null; value:number|null}>;
  ops_by_event:Record<string,number>;
  source_health:{sources:Array<{source:string; success_count:number; failure_count:number; success_rate:number|null;
    last_failure_ts:string|null; last_failure_detail:string|null; in_cooldown:boolean}>};
  data_quality:Array<{symbol:string; data_as_of:string; bars:number; missing_pct:number|null; price_jumps:number; non_trading_pct:number|null}>;
};

function Log({ report }: {report:Report}) {
  const [event,setEvent] = useState("");
  return <section className="workspace-section">
    <SectionHeader title="运行日志" subtitle="最新 50 条">
      <select className="episode-select" aria-label="事件筛选" value={event} onChange={e=>setEvent(e.target.value)}>
        <option value="">全部事件</option>{Object.entries(report.ops_by_event).map(([key,n])=><option key={key} value={key}>{key} ({n})</option>)}
      </select>
    </SectionHeader>
    <Records key={event} headers={["时间","来源","级别","事件","标的","数值","详情"]}
      rows={report.ops.filter(row=>!event || row.event===event).map(row=>[row.ts,row.source,row.level,row.event,row.symbol,row.value,row.detail])} />
  </section>;
}

export default function Operations({targetDate,refreshKey,onRetry,renderTrades}:PageProps & {renderTrades:(rows:Trade[])=>React.ReactNode}) {
  const [days,setDays] = useState("7");
  const { data,loading,error } = useApiResource<Report>("/api/v1/operations?date="+targetDate+"&source_health_days="+days,refreshKey);
  return <>
    <SectionHeader title="运行概况" subtitle="截至当前 · 日志与成交不随分析日期回溯">
      <select className="episode-select" value={days} aria-label="数据源统计窗口" onChange={e=>setDays(e.target.value)}>
        {[1,7,30,90].map(n=><option key={n} value={n}>数据源近 {n} 天</option>)}
      </select>
    </SectionHeader>
    {loading ? <LoadingBlock /> : !data ? <ErrorBlock message={error ?? "运行数据不可用"} onRetry={onRetry} /> : <>
      <Metrics items={{"24h 事件":data.total_24h,"24h 拦截":data.reject_24h,数据源:data.source_health.sources.length,
        冷却中:data.source_health.sources.filter(s=>s.in_cooldown).length,"近期平仓（最多 30 笔）":data.trades.length}} />
      {data.splits_changed && <p className="inline-warning">拆股配置已变化，缓存行情可能仍使用旧口径。</p>}
      <SectionHeader title="数据源健康" subtitle={"近 "+days+" 天"} />
      <Records headers={["来源","成功","失败","成功率","冷却中","最近失败","失败原因"]}
        rows={data.source_health.sources.map(s=>[s.source,s.success_count,s.failure_count,
          <span className={s.failure_count ? "tone-text-yellow":"tone-text-green"}>{percent(s.success_rate == null ? null : s.success_rate*100)}</span>,
          s.in_cooldown?"是":"否",s.last_failure_ts?.slice(0,19).replace("T"," "),s.last_failure_detail])} />
      <section className="workspace-section">
        <SectionHeader title="行情质量" subtitle={"截至 "+shortDate(data.as_of)+" · 近 90 天"} />
        <ErrorsNotice errors={data.errors} />
        <Records headers={["标的","最新行情","K 线数","缺失率","价格跳变","非交易占比"]}
          rows={data.data_quality.map(q=>[q.symbol,shortDate(q.data_as_of),q.bars,percent(q.missing_pct,2),q.price_jumps,percent(q.non_trading_pct,2)])} />
        <details className="research-disclosure"><summary>观察列表行业分布</summary>
          <Records headers={["行业","数量","标的"]} rows={Object.entries(data.sectors).map(([name,list])=>[name,list.length,list.join(" · ")])} />
        </details>
      </section>
      <Log report={data} />
      {renderTrades(data.trades)}
    </>}
  </>;
}
