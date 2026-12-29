from typing import Any, Optional

from pydantic import BaseModel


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


class RealizedWindow(BaseModel):
    as_of: str
    period: str
    since: Optional[str] = None
    until: str
    realized: RealizedPnl


class StrategyPnl(BaseModel):
    as_of: str
    unrealized_basis: str
    unrealized: UnrealizedPnl


class PnlResponse(RealizedWindow, StrategyPnl):
    mixed_total: float


class DecisionHistoryResponse(BaseModel):
    days: int
    counts: dict[str, int]
    by_risk_light: dict[str, dict[str, int]]
    attribution: dict[str, Any]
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
