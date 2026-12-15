from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from api.dependencies import get_cache, get_config, get_provider
from api.schemas.risk import (
    RiskReportResponse,
    RiskAnalyticsResponse,
    WhatIfResponse,
    AlertHistoryResponse,
    KillSwitchStatusResponse,
)
from api.services.audit import build_alert_history, build_kill_switch_status
from api.services import local_actions as actions
from api.services.performance import build_risk_report
from api.services.risk_analytics import (
    RiskDataUnavailable,
    build_risk_analytics,
    build_what_if,
)
from data import DataProvider
from data.cache import CacheManager

router = APIRouter()


@router.get("/risk-report", response_model=RiskReportResponse)
def risk_report(
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    report = build_risk_report(config, provider, cache)
    return {**report, "send_token": actions.remember("report", report)}


@router.post("/risk-report/send", dependencies=[Depends(actions.require_local)])
def send_report(body: actions.Confirmation):
    actions.send_report(body.token)
    return {"message": "已推送到飞书"}


@router.get("/risk/analytics", response_model=RiskAnalyticsResponse)
def risk_analytics(
    source: Literal["hypothetical", "watchlist"] = "hypothetical",
    years: int = Query(default=5, ge=1, le=15),
    coverage_confidence: float = Query(default=0.95),
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    if coverage_confidence not in (0.95, 0.99):
        raise HTTPException(status_code=422, detail="coverage_confidence 只能是 0.95 或 0.99")
    try:
        return build_risk_analytics(
            config, source, years, target_date or date.today(), provider,
            coverage_confidence,
        )
    except RiskDataUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/risk/what-if", response_model=WhatIfResponse)
def risk_what_if(
    source: Literal["hypothetical", "watchlist"] = "hypothetical",
    years: int = Query(default=5, ge=1, le=15),
    preset: Literal["current", "risk_parity", "equal_weight", "drop_top", "halve_top"] = "risk_parity",
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    try:
        return build_what_if(
            config, source, years, target_date or date.today(), preset, provider,
        )
    except RiskDataUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/history/alerts", response_model=AlertHistoryResponse)
def alert_history(
    days: int = Query(default=30, ge=1, le=365),
    alert_type: str | None = Query(default=None, pattern=r"^[a-z_]{1,40}$"),
    limit: int = Query(default=200, ge=1, le=1000),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    return build_alert_history(cache, days, alert_type, limit)


@router.get("/kill-switch/status", response_model=KillSwitchStatusResponse)
def kill_switch_status(cache: CacheManager = Depends(get_cache)) -> dict:
    return build_kill_switch_status(cache)
