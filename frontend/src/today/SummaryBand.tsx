import { Activity, ArrowDownRight, ChartNoAxesCombined, Radar, ShieldCheck, ShieldMinus, ArrowUpRight, ShieldAlert } from "lucide-react";
import { percent, regimeText, riskTone } from "../format";
import "./summary.css";
import type { DecisionSummary } from "../types";
import { ErrorBlock, LoadingBlock, RiskBadge } from "../components/Shared";
import ConfirmAction from "../components/ConfirmAction";

function verdictTone(summary: DecisionSummary): string {
  if (summary.trading_paused || summary.verdict_code === "red") return "red";
  if (summary.verdict_code === "all_blocked" || summary.verdict_code === "top_caution") return "yellow";
  return riskTone(summary.risk_level);
}

export default function SummaryBand({ data, loading, error, onRetry }: {
  data: DecisionSummary | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  if (loading) return <section className="summary-band summary-loading"><LoadingBlock rows={2} /></section>;
  if (error || !data) return <section className="summary-band"><ErrorBlock message={error ?? "决策摘要不可用"} onRetry={onRetry} /></section>;
  const deltaValue = data.risk_delta?.var_pct;
  const delta = typeof deltaValue === "number" ? deltaValue : null;
  const deltaIsZero = delta !== null && Math.abs(delta) < 0.005;
  return (
    <section className={`summary-band summary-${verdictTone(data)}`} aria-label="今日决策摘要">
      <div className="summary-main">
        <div className="summary-overline"><Activity size={15} aria-hidden="true" /> 决策摘要 <time dateTime={data.target_date}>{data.target_date}</time></div>
        <div className="summary-verdict">{data.verdict_text}</div>
        <div className="summary-context">
          <RiskBadge level={data.risk_level} />
          {data.regime && <span>{regimeText(data.regime)}</span>}
          {data.trading_paused && <span className="summary-paused"><ShieldAlert size={14} />交易暂停</span>}
        </div>
      </div>
      <div className="summary-stats">
        <div className="summary-stat"><a href="#today-signals"><Radar size={14}/>今日信号<ArrowUpRight size={13}/></a><strong>{data.signals_total}</strong></div>
        <div className="summary-stat"><span><ShieldMinus size={14}/>门禁限制</span><strong>{data.rejected_count}</strong></div>
        <div className="summary-stat">
          <span><ChartNoAxesCombined size={14}/>VaR 较前次</span>
          <strong className={delta == null || deltaIsZero ? "" : delta > 0 ? "tone-text-red" : "tone-text-green"}>
            {delta == null ? "—" : <>{!deltaIsZero && (delta > 0 ? <ArrowUpRight size={15} /> : <ArrowDownRight size={15} />)}{percent(Math.abs(delta), 2)}</>}
          </strong>
          {data.risk_delta?.comparison_date && <small>对比 {String(data.risk_delta.comparison_date)}</small>}
        </div>
        <div className="summary-stat"><a href={`/risk/analytics?date=${data.target_date}`}><ShieldCheck size={14}/>组合 VaR<ArrowUpRight size={13}/></a><strong>{percent(data.risk_snapshot?.var_pct, 2)}</strong>
          {data.snapshot_token && <ConfirmAction key={data.snapshot_token} token={data.snapshot_token} day={data.target_date}/>}
        </div>
      </div>
      {(data.rejected.length > 0 || data.errors.length > 0) && (
        <details className="summary-details">
          <summary>判定详情</summary>
          {data.risk_reasons.length > 0 && <ul>{data.risk_reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul>}
          {data.rejected.map((item, index) => <p key={index}>{item.symbol} · {item.strategy} · {item.reason}</p>)}
          {data.errors.map((item, index) => <p key={`error-${index}`}>{item}</p>)}
        </details>
      )}
    </section>
  );
}
