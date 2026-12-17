from datetime import date
from typing import Any, Literal, Optional

from pydantic import BaseModel


class ResearchObject(BaseModel):
    asset_id: str
    symbol: str
    group: Literal["fixed", "tracking", "benchmark"]
    kind: Literal["stock", "etf"]
    status: Literal["local", "verified", "pending", "expired", "conflict"]
    listed: bool
    name: str | None
    exchange: str | None = None
    cusip: str | None = None
    source: str | None = None
    url: str | None = None
    checked: date | None = None
    valid_until: date | None = None


class ResearchCatalog(BaseModel):
    as_of: date
    rows: list[ResearchObject]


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


class DecisionCardFile(BaseModel):
    format: str
    name: str
    available: bool
    size_bytes: Optional[int] = None
    url: Optional[str] = None


class DecisionCardsResponse(BaseModel):
    files: list[DecisionCardFile]


class StrategyComparisonResponse(BaseModel):
    symbol: str
    years: int
    target_date: str
    rows: list[dict[str, Any]]
    errors: list[str]


class CardValuation(BaseModel):
    symbol: str
    price_date: str | None
    close: float | None
    adjusted_pe: float | None
    implied_growth_pct: float | None


class CardValuationsResponse(BaseModel):
    revision: int
    target_date: str
    snapshot_date: str
    items: list[CardValuation]
