from typing import Any, Literal, Optional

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
    vix_spy_warning: Optional[Literal["both_up", "both_down"]] = None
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
