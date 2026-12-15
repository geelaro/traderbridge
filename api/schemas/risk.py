from typing import Any, Optional

from pydantic import BaseModel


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


class AlertHistoryResponse(BaseModel):
    days: int
    total: int
    by_type: dict[str, int]
    by_day: dict[str, int]
    items: list[dict[str, Any]]


class KillSwitchStatusResponse(BaseModel):
    active: bool
    reason: str
    triggered_at: str
    history: list[dict[str, Any]]
