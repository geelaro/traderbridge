"""JSON contracts for the local dashboard API."""

from typing import Any, Optional

from pydantic import BaseModel, Field


class Sentiment(BaseModel):
    score: Optional[float] = None
    label: str = "数据不可用"
    as_of: Optional[str] = None
    rsi14: Optional[float] = None
    vs_ma200_pct: Optional[float] = None


class Benchmark(BaseModel):
    symbol: str
    label: str
    level: Optional[str] = None
    as_of: Optional[str] = None
    close: Optional[float] = None
    sentiment: Sentiment = Field(default_factory=Sentiment)
    return_5d_pct: Optional[float] = None
    return_20d_pct: Optional[float] = None


class TrendPoint(BaseModel):
    date: str
    spy: Optional[float] = None
    qqq: Optional[float] = None


class FearGreedReading(BaseModel):
    score: float
    rating: str


class MarketStateResponse(BaseModel):
    target_date: str
    level: str
    reasons: list[str]
    top_risk_level: str
    top_risk_reasons: list[str]
    regime: Optional[str] = None
    volatility: Optional[str] = None
    sentiment: Sentiment
    vix: Optional[float] = None
    vix_source: Optional[str] = None
    vix_eod_as_of: Optional[str] = None
    fear_greed: Optional[FearGreedReading] = None
    benchmarks: list[Benchmark]
    trend: list[TrendPoint]
    errors: list[str]


class SignalItem(BaseModel):
    symbol: str
    name: str
    strategy: str
    primary: bool
    action: str
    action_label: str
    action_reason: str
    bar_date: str
    price: float
    atr: float
    indicators: dict[str, float]
    sentiment: Optional[Sentiment] = None
    directional_risk: dict[str, Any] = Field(default_factory=dict)
    stop_price: Optional[float] = None
    target_price: Optional[float] = None
    stop_pct: Optional[float] = None
    target_pct: Optional[float] = None
    other_strategies: list[dict[str, Any]] = Field(default_factory=list)


class TriggerPath(BaseModel):
    level: str
    missing: list[str]
    met: list[str]


class StrategyAlert(BaseModel):
    symbol: str
    strategy: str
    primary: bool
    bar_date: str
    action: str
    action_label: str
    level: str
    paths: list[TriggerPath]


class SignalsResponse(BaseModel):
    target_date: str
    requested_symbols: int
    observed_symbols: int
    missing_symbols: list[str]
    counts: dict[str, int]
    scan_count: int
    strategy_distribution: dict[str, int]
    proximity: list[dict[str, Any]]
    strategy_alerts: list[StrategyAlert]
    alerts_unavailable: list[str]
    items: list[SignalItem]
    errors: list[str]


class PositionItem(BaseModel):
    symbol: str
    strategy: str
    status: str
    direction: str
    action: Optional[str] = None
    entry_date: Optional[str] = None
    entry_price: Optional[float] = None
    current_price: Optional[float] = None
    price_as_of: Optional[str] = None
    pnl_pct: Optional[float] = None
    stop_price: Optional[float] = None
    distance_pct: Optional[float] = None
    days_held: Optional[int] = None
    sentiment: Optional[Sentiment] = None
    near_stop: bool = False


class PositionsResponse(BaseModel):
    target_date: str
    items: list[PositionItem]
    open_count: int
    near_stop_count: int
    errors: list[str]


class WatchlistItem(BaseModel):
    symbol: str
    name: str
    active: str


class ContextResponse(BaseModel):
    watchlist: list[WatchlistItem]


class CurvePoint(BaseModel):
    date: str
    value: Optional[float] = None


class BacktestMetrics(BaseModel):
    initial_capital: float
    final_equity: float
    total_return_pct: float
    cagr_pct: float
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: float
    win_rate_pct: float
    profit_factor: Optional[float] = None
    total_trades: int
    buy_hold_return_pct: Optional[float] = None
    avg_win_pct: Optional[float] = None
    avg_loss_pct: Optional[float] = None
    avg_win: Optional[float] = None
    avg_loss: Optional[float] = None
    avg_hold_days: Optional[float] = None


class BacktestTrade(BaseModel):
    symbol: Optional[str] = None
    direction: str
    entry_date: str
    exit_date: Optional[str] = None
    quantity: int
    entry_price: Optional[float] = None
    exit_price: Optional[float] = None
    pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    exit_reason: str
    holding_days: Optional[int] = None


class RiskAdjusted(BaseModel):
    n_obs: int
    annual_return_pct: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    sharpe: Optional[float] = None
    sortino: Optional[float] = None
    calmar: Optional[float] = None
    omega: Optional[float] = None
    pain_index_pct: Optional[float] = None
    pain_ratio: Optional[float] = None


class DrawdownEpisode(BaseModel):
    peak_date: str
    trough_date: str
    recovery_date: Optional[str] = None
    depth_pct: Optional[float] = None
    duration_to_trough_days: Optional[int] = None
    duration_to_recovery_days: Optional[int] = None


class RecoveryStats(BaseModel):
    n_episodes: int
    median_days: Optional[float] = None
    p75_days: Optional[float] = None
    p95_days: Optional[float] = None
    max_days: Optional[float] = None
    still_in_drawdown: bool
    current_dd_days: Optional[int] = None


class DrawdownSummary(BaseModel):
    max_drawdown_pct: Optional[float] = None
    avg_drawdown_pct: Optional[float] = None
    pct_time_underwater: Optional[float] = None
    top_episodes: list[DrawdownEpisode]
    recovery_stats: RecoveryStats


class BacktestResponse(BaseModel):
    strategy: str
    start: str
    end: str
    data_as_of: str
    metrics: BacktestMetrics
    equity: list[CurvePoint]
    trades: list[BacktestTrade]
    risk_adjusted: Optional[RiskAdjusted] = None
    drawdown: Optional[DrawdownSummary] = None
    underwater: list[CurvePoint]


class SingleBacktestResponse(BacktestResponse):
    symbol: str
    bars: int
    buy_hold: list[CurvePoint]
    latest_indicators: dict[str, float]


class PortfolioBacktestResponse(BacktestResponse):
    symbols: list[str]
    allocation: str
    rejection_count: int
    rejection_reasons: dict[str, int]
    portfolio_risk: dict[str, Any]
    pnl_attribution: dict[str, Any]
    drawdown_attribution: list[dict[str, Any]]


class RealizedTrade(BaseModel):
    symbol: str
    side: str
    qty: int
    entry_price: float
    exit_price: float
    pnl: float
    pnl_pct: float
    exit_date: str
    order_id: Optional[str] = None


class RealizedPnl(BaseModel):
    total: float
    n_trades: int
    n_wins: int
    n_losses: int
    win_rate_pct: float
    avg_win: float
    avg_loss: float
    by_symbol: dict[str, float]
    by_month: dict[str, float]
    trades: list[RealizedTrade]


class UnrealizedPosition(BaseModel):
    symbol: str
    entry_price: float
    current_price: float
    shares: float
    direction: str
    pnl: float
    pnl_pct: float
    strategy: Optional[str] = None
    entry_date: Optional[str] = None


class UnrealizedPnl(BaseModel):
    total: float
    n_positions: int
    n_winning: int
    n_losing: int
    by_symbol: list[UnrealizedPosition]


class PnlResponse(BaseModel):
    as_of: str
    period: str
    since: Optional[str] = None
    until: str
    unrealized_basis: str
    realized: RealizedPnl
    unrealized: UnrealizedPnl
    mixed_total: float


class RiskReportSection(BaseModel):
    title: str
    summary: str
    metrics: dict[str, Any]
    tables: list[dict[str, Any]]
    warnings: list[str]


class RiskReportResponse(BaseModel):
    markdown: str
    send_token: str
    as_of: str
    watchlist_size: int
    sections: list[RiskReportSection]


class ForwardHorizon(BaseModel):
    horizon: int
    n: int
    median: Optional[float] = None
    mean: Optional[float] = None
    std: Optional[float] = None
    win_rate: Optional[float] = None
    sharpe: Optional[float] = None
    min: Optional[float] = None
    max: Optional[float] = None
    p25: Optional[float] = None
    p75: Optional[float] = None


class ForwardSample(BaseModel):
    date: str
    returns: dict[str, Optional[float]]


class ForwardReturnsResponse(BaseModel):
    symbol: str
    strategy: str
    direction: str
    start: str
    end: str
    data_as_of: str
    bars: int
    requested_horizons: list[int]
    n_signals: int
    best_horizon: Optional[int] = None
    verdict: str
    horizons: list[ForwardHorizon]
    samples: list[ForwardSample]


class BrinsonTotals(BaseModel):
    portfolio_return: float
    benchmark_return: float
    active_return: float
    allocation: float
    selection: float
    interaction: float


class BrinsonSector(BaseModel):
    sector: str
    w_p: float
    w_b: float
    r_p: float
    r_b: float
    allocation: float
    selection: float
    interaction: float
    total: float


class BrinsonResponse(BaseModel):
    source: str
    fallback_to_watchlist: bool
    period: str
    start: str
    end: str
    symbols: list[str]
    missing_symbols: list[str]
    excluded_short_symbols: list[str]
    symbol_data_as_of: dict[str, str]
    benchmark_data_as_of: dict[str, str]
    missing_benchmark_etfs: list[str]
    totals: BrinsonTotals
    by_sector: list[BrinsonSector]


class FactorPortfolioSummary(BaseModel):
    total_return_pct: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    total_trades: int


class FactorLoading(BaseModel):
    name: str
    beta: Optional[float] = None
    tstat: Optional[float] = None
    pvalue: Optional[float] = None
    significant: bool


class FactorRegression(BaseModel):
    alpha_daily: Optional[float] = None
    alpha_annual: Optional[float] = None
    alpha_tstat: Optional[float] = None
    alpha_pvalue: Optional[float] = None
    alpha_is_significant: bool
    r_squared: Optional[float] = None
    adj_r_squared: Optional[float] = None
    n_obs: int
    verdict: str
    factors: list[FactorLoading]


class AnnualContribution(BaseModel):
    year: int
    values: dict[str, Optional[float]]


class RollingAlphaPoint(BaseModel):
    date: str
    alpha_daily: Optional[float] = None
    alpha_annual: Optional[float] = None
    alpha_tstat: Optional[float] = None
    r_squared: Optional[float] = None


class FactorAttributionResponse(BaseModel):
    strategy: str
    allocation: str
    mode: str
    start: str
    end: str
    symbols: list[str]
    portfolio_data_as_of: str
    factor_data_as_of: str
    portfolio: FactorPortfolioSummary
    regression: FactorRegression
    annual_contribution: list[AnnualContribution]
    rolling_window: int
    rolling: list[RollingAlphaPoint]
    rolling_warning: Optional[str] = None


class RiskPortfolioFields(BaseModel):
    source: str
    fallback_to_watchlist: bool
    requested_symbols: list[str]
    used_symbols: list[str]
    missing_symbols: list[str]
    excluded_short_symbols: list[str]
    symbol_data_as_of: dict[str, str]
    start: str
    end: str


class RiskAnalyticsResponse(RiskPortfolioFields):
    lookback_years: int
    risk_start: str
    weights: dict[str, float]
    n_return_bars: int
    concentration: dict[str, Any]
    correlation: Optional[dict[str, Any]] = None
    var: Optional[dict[str, Any]] = None
    evt: Optional[dict[str, Any]] = None
    forward_var: Optional[dict[str, Any]] = None
    coverage_confidence: float
    coverage: Optional[dict[str, Any]] = None
    stress: Optional[dict[str, Any]] = None
    decomposition: Optional[dict[str, Any]] = None
    risk_parity_weights: Optional[dict[str, float]] = None
    errors: list[str]


class WhatIfResponse(RiskPortfolioFields):
    preset: str
    before_weights: dict[str, float]
    after_weights: dict[str, float]
    comparison: dict[str, Any]


class AnalogHorizon(BaseModel):
    horizon: int
    n: int
    mean_pct: Optional[float] = None
    median_pct: Optional[float] = None
    win_rate_pct: Optional[float] = None


class HistoricalAnalogResponse(BaseModel):
    symbol: str
    start: str
    end: str
    data_as_of: str
    close: float
    drop_pct: float
    macro_tag: str
    threshold_pct: float
    threshold_met: bool
    historical_event_count: int
    summary_by_tag: list[dict[str, Any]]
    closest: list[dict[str, Any]]
    same_tag_stats: list[AnalogHorizon]


class MonteCarloResponse(BaseModel):
    symbol: str
    strategy: str
    start: str
    end: str
    data_as_of: str
    n_trades: int
    simulations: int
    seed: int
    sufficient_trades: bool
    win_rate_pct: Optional[float] = None
    median_max_drawdown_pct: Optional[float] = None
    p95_max_drawdown_pct: Optional[float] = None
    risk_level: Optional[str] = None
    max_drawdowns_pct: list[float]


class SignalHistoryResponse(BaseModel):
    days: int
    event_count: int
    symbol_count: int
    open_count: int
    close_count: int
    items: list[dict[str, Any]]


class DecisionHistoryResponse(BaseModel):
    days: int
    counts: dict[str, int]
    by_risk_light: dict[str, dict[str, int]]
    attribution: dict[str, Any]
    items: list[dict[str, Any]]


class AlertHistoryResponse(BaseModel):
    days: int
    total: int
    by_type: dict[str, int]
    by_day: dict[str, int]
    items: list[dict[str, Any]]


class OperationsResponse(BaseModel):
    as_of: str
    source_health_days: int
    sectors: dict[str, list[str]]
    trades: list[dict[str, Any]]
    trades_total_pnl: float
    ops: list[dict[str, Any]]
    ops_by_event: dict[str, int]
    reject_24h: int
    total_24h: int
    source_health: dict[str, Any]
    data_quality: list[dict[str, Any]]
    splits_changed: bool
    errors: list[str]


class ConfigurationResponse(BaseModel):
    revision: str
    watchlist: list[dict[str, Any]]
    strategy_names: list[str]
    strategy_params: dict[str, Any]
    settings: dict[str, Any]


class DecisionCardFile(BaseModel):
    format: str
    name: str
    available: bool
    size_bytes: Optional[int] = None
    url: Optional[str] = None


class DecisionCardsResponse(BaseModel):
    files: list[DecisionCardFile]


class DecisionSummaryResponse(BaseModel):
    snapshot_token: Optional[str] = None
    target_date: str
    verdict_code: str
    verdict_text: str
    risk_level: str
    risk_reasons: list[str]
    top_risk_level: str
    top_risk_reasons: list[str]
    sentiment: Sentiment
    regime: Optional[str] = None
    volatility: Optional[str] = None
    signals: list[SignalItem]
    signals_total: int
    rejected: list[dict[str, str]]
    rejected_count: int
    risk_snapshot: Optional[dict[str, Any]] = None
    risk_delta: Optional[dict[str, Any]] = None
    live_risk: Optional[dict[str, Any]] = None
    trading_paused: bool
    pause_reason: str
    errors: list[str]


class StrategyComparisonResponse(BaseModel):
    symbol: str
    years: int
    target_date: str
    rows: list[dict[str, Any]]
    errors: list[str]


class KillSwitchStatusResponse(BaseModel):
    active: bool
    reason: str
    triggered_at: str
    history: list[dict[str, Any]]
