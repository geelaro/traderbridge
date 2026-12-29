from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query

from api.dependencies import get_cache, get_config, get_provider
from api.schemas.performance import (
    DecisionHistoryResponse, OperationsResponse, PnlResponse, RealizedWindow, StrategyPnl,
)
from api.services.audit import build_decision_history
from api.services.operations import build_operations
from api.services.json_values import json_value
from api.services.performance import build_pnl, realized_window, strategy_pnl
from data import DataProvider
from data.cache import CacheManager

router = APIRouter()


Period = Literal["all", "7d", "30d", "90d", "1y", "ytd"]


@router.get("/pnl/realized", response_model=RealizedWindow)
def realized(
    period: Period = "all",
    target_date: date | None = Query(default=None, alias="date"),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    return json_value(realized_window(target_date or date.today(), period, cache))


@router.get("/pnl/strategy", response_model=StrategyPnl)
def strategy(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    return json_value(strategy_pnl(config, target_date or date.today(), provider))


@router.get("/pnl", response_model=PnlResponse)
def pnl(
    period: Period = "all",
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    return build_pnl(config, target_date or date.today(), period, provider, cache)


@router.get("/history/decisions", response_model=DecisionHistoryResponse)
def decision_history(
    days: int = Query(default=90, ge=1, le=365),
    decision_type: str | None = Query(default=None, pattern=r"^[a-z_]{1,40}$"),
    symbol: str | None = Query(default=None, pattern=r"^[A-Za-z0-9^._-]{1,20}$"),
    risk_light: Literal["green", "yellow", "red"] | None = None,
    limit: int = Query(default=200, ge=1, le=2000),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    return build_decision_history(cache, days, decision_type,
                                  symbol.upper() if symbol else None, risk_light, limit)


@router.get("/operations", response_model=OperationsResponse)
def operations(
    target_date: date | None = Query(default=None, alias="date"),
    source_health_days: int = Query(default=7, ge=1, le=90),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    return build_operations(config, target_date or date.today(), provider, cache,
                            source_health_days)
