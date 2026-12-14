export type Tone = "green" | "yellow" | "red" | "neutral";

export interface Sentiment {
  score: number | null;
  label: string;
  as_of: string | null;
  rsi14: number | null;
  vs_ma200_pct: number | null;
}

export interface Benchmark {
  symbol: string;
  label: string;
  level: string | null;
  as_of: string | null;
  close: number | null;
  sentiment: Sentiment;
  return_5d_pct: number | null;
  return_20d_pct: number | null;
}

export interface TrendPoint {
  date: string;
  spy: number | null;
  qqq: number | null;
}

export interface MarketState {
  target_date: string;
  level: string;
  reasons: string[];
  top_risk_level: string;
  top_risk_reasons: string[];
  regime: string | null;
  volatility: string | null;
  sentiment: Sentiment;
  vix: number | null;
  vix_source: string | null;
  vix_eod_as_of: string | null;
  benchmarks: Benchmark[];
  trend: TrendPoint[];
  errors: string[];
}

export interface DirectionalRisk {
  level: string | null;
  reasons: string[];
}

export interface SignalItem {
  symbol: string;
  name: string;
  strategy: string;
  primary: boolean;
  action: string;
  action_label: string;
  action_reason: string;
  bar_date: string;
  price: number;
  atr: number;
  indicators: Record<string, number>;
  sentiment: Sentiment | null;
  directional_risk: Record<string, DirectionalRisk>;
  stop_price: number | null;
  target_price: number | null;
  stop_pct: number | null;
  target_pct: number | null;
  other_strategies: Array<{
    strategy: string;
    primary: boolean;
    action_label: string;
    bar_date: string | null;
  }>;
}

export interface ProximityWarning {
  level: string;
  direction: string;
  type: string;
  message: string;
  metric: number;
}

export interface ProximityItem {
  symbol: string;
  max_level: string;
  n_warnings: number;
  n_strategies: number;
  by_strategy: Record<string, ProximityWarning[]>;
}

export interface SignalsResponse {
  target_date: string;
  requested_symbols: number;
  observed_symbols: number;
  missing_symbols: string[];
  counts: Record<string, number>;
  scan_count: number;
  strategy_distribution: Record<string, number>;
  proximity: ProximityItem[];
  items: SignalItem[];
  errors: string[];
}

export interface PositionItem {
  symbol: string;
  strategy: string;
  status: string;
  direction: string;
  action: string | null;
  entry_date: string | null;
  entry_price: number | null;
  current_price: number | null;
  price_as_of: string | null;
  pnl_pct: number | null;
  stop_price: number | null;
  distance_pct: number | null;
  days_held: number | null;
  sentiment: Sentiment | null;
  near_stop: boolean;
}

export interface PositionsResponse {
  target_date: string;
  items: PositionItem[];
  open_count: number;
  near_stop_count: number;
  errors: string[];
}

export interface DecisionSummary {
  target_date: string;
  verdict_code: string;
  verdict_text: string;
  risk_level: string;
  risk_reasons: string[];
  top_risk_level: string;
  top_risk_reasons: string[];
  sentiment: Sentiment;
  regime: string | null;
  volatility: string | null;
  signals_total: number;
  rejected: Array<{ symbol: string; strategy: string; reason: string }>;
  rejected_count: number;
  risk_snapshot: Record<string, number> | null;
  risk_delta: Record<string, number | string> | null;
  live_risk: Record<string, unknown> | null;
  trading_paused: boolean;
  pause_reason: string;
  errors: string[];
}
