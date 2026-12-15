from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from api.dependencies import get_cache, get_config, get_provider
from api.schemas.today import (
    MarketStateResponse,
    SignalsResponse,
    PositionsResponse,
    ContextResponse,
    DecisionSummaryResponse,
)
from api.services.decision_summary import build_decision_summary
from api.services import local_actions as actions
from api.services.today import (
    build_context,
    build_market_state,
    build_positions,
    build_signals,
    cnn_fear_greed,
)
from data import DataProvider
from data.cache import CacheManager

router = APIRouter()


@router.get("/context", response_model=ContextResponse)
def context(config: dict = Depends(get_config)) -> dict:
    return build_context(config)


@router.get("/market-state", response_model=MarketStateResponse)
def market_state(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    day = target_date or date.today()
    market = build_market_state(config, day, provider)
    return {**market, "fear_greed": cnn_fear_greed(day)}


@router.get("/signals", response_model=SignalsResponse)
def signals(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    return build_signals(config, target_date or date.today(), provider)


@router.get("/position-watch", response_model=PositionsResponse)
def position_watch(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    return build_positions(config, target_date or date.today(), provider)


@router.get("/decision-summary", response_model=DecisionSummaryResponse)
def decision_summary(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    summary = build_decision_summary(config, target_date or date.today(), provider, cache)
    if summary.get("risk_snapshot"):
        summary["snapshot_token"] = actions.remember(
            "snapshot", (summary["target_date"], summary["risk_snapshot"]),
        )
    return summary


@router.post("/decision-summary/snapshot", dependencies=[Depends(actions.require_local)])
def save_snapshot(body: actions.Confirmation, cache: CacheManager = Depends(get_cache)):
    day, snapshot = actions.consume("snapshot", body.token)
    cache.save_risk_snapshot(day, snapshot)
    return {"message": f"已保存 {day} 风险快照"}
