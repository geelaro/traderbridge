import { useState } from "react";
import { Activity, AlertTriangle, TrendingUp } from "lucide-react";
import { money, number, percent, regimeText, riskText, riskTone, shortDate, signedTone } from "../format";
import type { Benchmark, MarketState } from "../types";
import { EmptyState, ErrorBlock, ErrorsNotice, LoadingBlock, RiskBadge, SectionHeader, SentimentTag, ToneValue } from "../components/Shared";

import TrendChart from "./TrendChart";

const ratings: Record<string, [string, string]> = {
  "extreme fear": ["极度恐惧", "red"],
  fear: ["恐惧", "red"],
  neutral: ["中性", "yellow"],
  greed: ["贪婪", "green"],
  "extreme greed": ["极度贪婪", "green"],
};

function vixStatus(value: number | null) {
  if (value == null || value <= 0 || !Number.isFinite(value)) return null;
  if (value < 18) return { label: "低波", tone: "green" };
  if (value <= 30) return { label: "偏高", tone: "yellow" };
  return { label: "极端恐慌", tone: "red" };
}

function MarketReadings({ data }: { data: MarketState }) {
  const vix = vixStatus(data.vix);
  const cnn = data.fear_greed;
  const [label, tone] = cnn ? ratings[cnn.rating] ?? [cnn.rating, "neutral"] : ["暂无数据", "neutral"];
  return (
    <div className="market-readings">
      <div>
        <span>VIX 恐慌指数</span>
        <div className="vix-reading">
          <strong className={`tone-text-${vix?.tone ?? "neutral"}`}>{number(vix ? data.vix : null, 1)}</strong>
          {vix && <small className={`status-chip tone-${vix.tone}`}>{vix.label}</small>}
        </div>
        <small>{!vix ? "暂无数据" : data.vix_source === "realtime" ? "实时" : `日线 · ${shortDate(data.vix_eod_as_of)}`}</small>
      </div>
      <div>
        <span>CNN 恐惧与贪婪指数</span>
        <strong className={`tone-text-${tone}`}>{number(cnn?.score ?? null, 0)}</strong>
        <small className={`status-chip tone-${tone}`}>{label}</small>
      </div>
    </div>
  );
}

function BenchmarkCard({ item }: { item: Benchmark }) {
  const score = item.sentiment.score;
  return (
    <div className="benchmark-card">
      <div className="benchmark-head">
        <div><strong>{item.symbol}</strong><span>{item.label !== item.symbol ? item.label : "市场基准"}</span></div>
        <span className={`benchmark-light tone-${riskTone(item.level)}`} role="img"
          aria-label={riskText(item.level)} title={riskText(item.level)} />
      </div>
      <div className="benchmark-main">
        <span className="benchmark-close">{item.close == null ? "情绪参考" : money(item.close, item.symbol)}</span>
        <div className="benchmark-sentiment">
          <SentimentTag sentiment={item.sentiment} />
          {score != null && (
            <span className="sentiment-scale" aria-hidden="true">
              <i style={{ left: `${Math.max(0, Math.min(score, 100))}%` }} />
            </span>
          )}
        </div>
      </div>
      <div className="benchmark-foot">
        <span>5日 <ToneValue tone={signedTone(item.return_5d_pct)}>{percent(item.return_5d_pct, 1, true)}</ToneValue></span>
        <span>20日 <ToneValue tone={signedTone(item.return_20d_pct)}>{percent(item.return_20d_pct, 1, true)}</ToneValue></span>
        <span className="benchmark-date">截至 {shortDate(item.as_of)}</span>
      </div>
    </div>
  );
}

export default function MarketSection({ data, loading, error, onRetry }: {
  data: MarketState | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  const [solo, setSolo] = useState<"spy" | "qqq" | null>(null);
  const latest = data?.trend[data.trend.length - 1];
  return (
    <section className="workspace-section market-section" aria-label="市场状态">
      <SectionHeader title="市场状态" subtitle={data?.benchmarks?.[0]?.as_of ? `行情截至 ${shortDate(data.benchmarks[0].as_of)}` : undefined}>
        {data && !loading && !error && <MarketReadings data={data} />}
      </SectionHeader>
      {loading ? <LoadingBlock rows={3} /> : error || !data ? <ErrorBlock message={error ?? "市场状态不可用"} onRetry={onRetry} /> : (
        <>
          <div className="market-grid">
            <div className="market-overview">
              <div className="market-meta-row">
                <RiskBadge level={data.level} />
                {data.vix_spy_warning && <span className="status-chip tone-yellow"
                  title="按最近两个连续美股交易日的收盘价比较，不使用盘中 VIX">
                  <AlertTriangle size={13} aria-hidden="true"/>
                  VIX/SPY 背离 · 收盘{data.vix_spy_warning === "both_up" ? "同涨" : "同跌"}
                </span>}
                <span><Activity size={15} aria-hidden="true" />{regimeText(data.regime)}</span>
                <span>波动 {data.volatility === "HIGH" ? "偏高" : data.volatility === "LOW" ? "偏低" : data.volatility === "NORMAL" ? "正常" : "待定"}</span>
              </div>
              <div className="benchmark-grid">
                {data.benchmarks.map((item) => <BenchmarkCard key={item.symbol} item={item} />)}
              </div>
            </div>
            <div className="market-chart-area">
              <div className="chart-heading"><TrendingUp size={16} aria-hidden="true" /><span>相对走势</span><small>近 90 根 K 线 · 起点 0%</small></div>
              {data.trend.length > 1 ? (
                <div className="chart-frame">
                  <TrendChart solo={solo} data={data.trend} />
                </div>
              ) : <EmptyState title="走势数据不足" />}
              {latest && data.trend.length > 1 && (
                <div className="chart-legend">
                  {(["spy", "qqq"] as const).map(key => (
                    <button key={key} type="button" aria-pressed={solo === key}
                      aria-label={"单独查看 " + key.toUpperCase()}
                      title={solo === key ? "恢复对比" : "单独查看 " + key.toUpperCase()}
                      onClick={() => setSolo(solo === key ? null : key)}>
                      <span className={"legend-" + key}/>{key.toUpperCase()}
                      <strong>{percent(latest[key], 1, true)}</strong>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
          {data.top_risk_level === "high" && <div className="inline-warning"><AlertTriangle size={15} aria-hidden="true" />大盘上涨过热，追高风险偏高</div>}
          {(data.reasons.length > 0 || data.top_risk_reasons.length > 0) && (
            <details className="reason-details">
              <summary>判定依据</summary>
              <ul>{[...data.reasons, ...data.top_risk_reasons].map((reason, index) => <li key={index}>{reason}</li>)}</ul>
            </details>
          )}
          <ErrorsNotice errors={data.errors} />
        </>
      )}
    </section>
  );
}
