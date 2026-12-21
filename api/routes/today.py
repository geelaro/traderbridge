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
from api.services.decision_summary import summarize_scan
from api.services.today_load import today_load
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
    with today_load("market", config, day, provider) as load:
        market = load.once("market", lambda: build_market_state(config, day, load))
        return {**market, "fear_greed": load.once("cnn", lambda: cnn_fear_greed(day))}


@router.get("/signals", response_model=SignalsResponse)
def signals(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    day = target_date or date.today()
    with today_load("signals", config, day, provider) as load:
        return load.signals(config, build_signals)


@router.get("/position-watch", response_model=PositionsResponse)
def position_watch(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    day = target_date or date.today()
    with today_load("positions", config, day, provider) as load:
        return build_positions(config, day, load)


@router.get("/decision-summary", response_model=DecisionSummaryResponse)
def decision_summary(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    day = target_date or date.today()
    with today_load("summary", config, day, provider) as load:
        market = load.once("market", lambda: build_market_state(config, day, load))
        scan = load.signals(config, build_signals)
        summary = summarize_scan(config, day, load, cache, market, scan)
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
