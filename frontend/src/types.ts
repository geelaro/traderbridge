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
  vix_spy_warning?: "both_up" | "both_down" | null;
  fear_greed: { score: number; rating: string } | null;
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

export interface StrategyAlert {
  symbol: string;
  strategy: string;
  primary: boolean;
  bar_date: string;
  action: "open_long" | "open_short" | "close_long" | "close_short";
  action_label: string;
  level: "alert" | "warn" | "info";
  paths: { level: string; missing: string[]; met: string[] }[];
}

export interface SignalsResponse {
  target_date: string;
  requested_symbols: number;
  observed_symbols: number;
  missing_symbols: string[];
  counts: Record<string, number>;
  scan_count: number;
  strategy_distribution: Record<string, number>;
  strategy_alerts: StrategyAlert[];
  alerts_unavailable: string[];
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
  snapshot_token?: string | null;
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

export interface ConfigurationResponse {
  revision: string;
  watchlist: Array<{ symbol: string; name: string; active: string; monitor?: string[] }>;
  strategy_names: string[];
}

export interface CurvePoint {
  date: string;
  value: number | null;
}

export interface BacktestTrade {
  symbol?: string | null;
  direction: string;
  entry_date: string;
  exit_date: string | null;
  quantity: number;
  entry_price: number | null;
  exit_price: number | null;
  pnl: number | null;
  pnl_pct: number | null;
  exit_reason: string;
  holding_days: number | null;
}

export interface SingleBacktestResponse {
  symbol: string;
  strategy: string;
  start: string;
  end: string;
  data_as_of: string;
  bars: number;
  metrics: {
    initial_capital: number;
    final_equity: number;
    total_return_pct: number;
    cagr_pct: number;
    sharpe_ratio: number | null;
    max_drawdown_pct: number;
    win_rate_pct: number;
    profit_factor: number | null;
    total_trades: number;
    buy_hold_return_pct: number | null;
    avg_win_pct: number | null;
    avg_loss_pct: number | null;
  };
  equity: CurvePoint[];
  buy_hold: CurvePoint[];
  underwater: CurvePoint[];
  trades: BacktestTrade[];
  risk_adjusted: {
    sortino: number | null;
    calmar: number | null;
    omega: number | null;
    pain_index_pct: number | null;
    pain_ratio: number | null;
  } | null;
  drawdown: {
    avg_drawdown_pct: number | null;
    pct_time_underwater: number | null;
    top_episodes: Array<{
      peak_date: string;
      trough_date: string;
      recovery_date: string | null;
      depth_pct: number | null;
    }>;
    recovery_stats: {
      median_days: number | null;
      still_in_drawdown: boolean;
      current_dd_days: number | null;
    };
  } | null;
  latest_indicators: Record<string, number>;
}

export interface StrategyComparisonResponse {
  symbol: string;
  years: number;
  target_date: string;
  rows: Array<{
    strategy: string;
    data_as_of: string;
    sharpe_ratio: number | null;
    total_return_pct: number;
    max_drawdown_pct: number;
    win_rate_pct: number;
    total_trades: number;
  }>;
  errors: string[];
}

export interface PortfolioBacktestResponse extends Pick<SingleBacktestResponse,
  "strategy" | "start" | "end" | "data_as_of" | "equity" | "underwater" | "trades" | "risk_adjusted" | "drawdown"> {
  symbols: string[];
  allocation: "equal" | "dynamic_equal";
  metrics: {
    initial_capital: number;
    final_equity: number;
    total_return_pct: number;
    cagr_pct: number;
    sharpe_ratio: number | null;
    max_drawdown_pct: number;
    win_rate_pct: number;
    profit_factor: number | null;
    total_trades: number;
    avg_win: number | null;
    avg_loss: number | null;
    avg_hold_days: number | null;
  };
  rejection_count: number;
  rejection_reasons: Record<string, number>;
  portfolio_risk: {
    current_drawdown_pct: number | null;
    longest_drawdown_bars: number;
    approx_exposure: CurvePoint[];
    last_exposure_pct: number | null;
    avg_exposure_pct: number | null;
    invested_time_pct: number | null;
    top_weights_pct: Record<string, number>;
  };
  pnl_attribution: {
    total_pnl: number;
    by_symbol: Array<{ symbol: string; pnl: number; trades: number; win_rate_pct: number }>;
    by_month: Array<{ month: string; pnl: number; trades: number }>;
  };
  drawdown_attribution: Array<{
    peak_date: string;
    trough_date: string;
    recovery_date: string | null;
    depth_pct: number;
    depth_usd: number;
    by_symbol: Array<{ symbol: string; pnl: number; n_trades: number; contribution_pct: number }>;
    unexplained_usd: number;
    n_trades_in_window: number;
  }>;
}
