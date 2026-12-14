"""Local dashboard API and optional production React bundle.

Run with: pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from utils.bootstrap import setup_runtime

setup_runtime()

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api.schemas import (
    BrinsonResponse,
    AlertHistoryResponse,
    ConfigurationResponse,
    ContextResponse,
    DecisionCardsResponse,
    DecisionHistoryResponse,
    DecisionSummaryResponse,
    FactorAttributionResponse,
    ForwardReturnsResponse,
    HistoricalAnalogResponse,
    KillSwitchStatusResponse,
    MarketStateResponse,
    MonteCarloResponse,
    OperationsResponse,
    PnlResponse,
    PortfolioBacktestResponse,
    PositionsResponse,
    RiskAnalyticsResponse,
    RiskReportResponse,
    SignalsResponse,
    SignalHistoryResponse,
    SingleBacktestResponse,
    StrategyComparisonResponse,
    WhatIfResponse,
)
from api.services.audit import (
    build_alert_history,
    build_decision_history,
    build_kill_switch_status,
    build_signal_history,
)
from api.services.decision_summary import build_decision_summary
from api.services import local_actions as actions
from api.services.operations import build_operations
from api.services.performance import build_pnl, build_risk_report
from api.services.research import (
    BacktestUnavailable,
    build_portfolio_backtest,
    build_single_backtest,
    build_strategy_comparison,
)
from api.services.research_factor import FactorUnavailable, build_factor_attribution
from api.services.research_extra import build_historical_analog, build_monte_carlo
from api.services.research_views import (
    ResearchUnavailable,
    build_brinson,
    build_forward_returns,
)
from api.services.risk_analytics import (
    RiskDataUnavailable,
    build_risk_analytics,
    build_what_if,
)
from api.services.today import (
    build_context,
    build_market_state,
    build_positions,
    build_signals,
    cnn_fear_greed,
)
from data import DataProvider
from data.cache import CacheManager
from strategy import STRATEGY_MAP
from utils.env import load_toml


app = FastAPI(title="TraderBridge Local API", version="1.0.0")
_CARD_DIR = Path(__file__).resolve().parents[1] / "docs" / "decision-cards"
_CARD_STEM = "portfolio-decision-cards"
_CARD_MIME = {"html": "text/html", "pdf": "application/pdf", "zip": "application/zip"}


@lru_cache(maxsize=1)
def get_provider() -> DataProvider:
    return DataProvider()


@lru_cache(maxsize=1)
def get_cache() -> CacheManager:
    return CacheManager()


def get_config() -> dict:
    return load_toml("watchlist.toml")


def _check_strategy(name: str) -> None:
    if name not in STRATEGY_MAP:
        raise HTTPException(status_code=422, detail=f"未知策略: {name}")


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/context", response_model=ContextResponse)
def context(config: dict = Depends(get_config)) -> dict:
    return build_context(config)


@app.get("/api/v1/market-state", response_model=MarketStateResponse)
def market_state(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    day = target_date or date.today()
    market = build_market_state(config, day, provider)
    return {**market, "fear_greed": cnn_fear_greed(day)}


@app.get("/api/v1/signals", response_model=SignalsResponse)
def signals(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    return build_signals(config, target_date or date.today(), provider)


@app.get("/api/v1/position-watch", response_model=PositionsResponse)
def position_watch(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    return build_positions(config, target_date or date.today(), provider)


@app.get("/api/v1/backtest/single", response_model=SingleBacktestResponse)
def single_backtest(
    symbol: str = Query(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9^._-]+$"),
    strategy: str = Query(default="weekly_macd_kdj"),
    years: int = Query(default=4, ge=1, le=10),
    target_date: date | None = Query(default=None, alias="date"),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    _check_strategy(strategy)
    try:
        return build_single_backtest(symbol.upper(), strategy, years, target_date or date.today(), provider)
    except BacktestUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/backtest/portfolio", response_model=PortfolioBacktestResponse)
def portfolio_backtest(
    strategy: str = Query(default="weekly_macd_kdj"),
    allocation: Literal["equal", "dynamic_equal"] = "dynamic_equal",
    years: int = Query(default=4, ge=1, le=10),
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    _check_strategy(strategy)
    try:
        return build_portfolio_backtest(
            config, strategy, allocation, years, target_date or date.today(), provider,
        )
    except BacktestUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/pnl", response_model=PnlResponse)
def pnl(
    period: Literal["all", "7d", "30d", "90d", "1y", "ytd"] = "all",
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    return build_pnl(config, target_date or date.today(), period, provider, cache)


@app.get("/api/v1/risk-report", response_model=RiskReportResponse)
def risk_report(
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    report = build_risk_report(config, provider, cache)
    return {**report, "send_token": actions.remember("report", report)}


@app.get("/api/v1/research/forward-returns", response_model=ForwardReturnsResponse)
def forward_returns(
    symbol: str = Query(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9^._-]+$"),
    strategy: str = Query(default="weekly_macd_kdj"),
    direction: int = Query(default=1),
    horizons: list[int] = Query(default=[30, 90, 180], alias="horizon"),
    years: int = Query(default=4, ge=1, le=10),
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    _check_strategy(strategy)
    if direction not in (-1, 1):
        raise HTTPException(status_code=422, detail="direction 只能是 -1 或 1")
    if not horizons or len(horizons) > 6 or any(not 1 <= h <= 504 for h in horizons):
        raise HTTPException(status_code=422, detail="horizon 需为 1-504 个交易日，最多 6 个")
    try:
        return build_forward_returns(
            config, symbol.upper(), strategy, direction, sorted(set(horizons)),
            years, target_date or date.today(), provider,
        )
    except ResearchUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/research/brinson", response_model=BrinsonResponse)
def brinson(
    source: Literal["hypothetical", "watchlist"] = "hypothetical",
    period: Literal["30d", "90d", "180d", "1y", "ytd"] = "180d",
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    try:
        return build_brinson(config, source, period, target_date or date.today(), provider)
    except ResearchUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/research/factor-attribution", response_model=FactorAttributionResponse)
def factor_attribution(
    strategy: str = Query(default="weekly_macd_kdj"),
    allocation: Literal["equal", "dynamic_equal"] = "dynamic_equal",
    mode: Literal["full", "ff3"] = "full",
    years: int = Query(default=4, ge=1, le=10),
    rolling_window: int = Query(default=252, ge=60, le=750),
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    _check_strategy(strategy)
    try:
        return build_factor_attribution(
            config, strategy, allocation, mode, years, rolling_window,
            target_date or date.today(), provider,
        )
    except (BacktestUnavailable, FactorUnavailable) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/risk/analytics", response_model=RiskAnalyticsResponse)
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


@app.get("/api/v1/risk/what-if", response_model=WhatIfResponse)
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


@app.get("/api/v1/research/historical-analog", response_model=HistoricalAnalogResponse)
def historical_analog(
    symbol: str = Query(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9^._-]+$"),
    years: int = Query(default=20, ge=5, le=25),
    threshold_pct: float = Query(default=-3.0, ge=-10, le=-1),
    top_n: int = Query(default=10, ge=5, le=30),
    target_date: date | None = Query(default=None, alias="date"),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    try:
        return build_historical_analog(
            symbol.upper(), target_date or date.today(), years,
            threshold_pct, top_n, provider,
        )
    except ResearchUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/research/monte-carlo", response_model=MonteCarloResponse)
def monte_carlo(
    symbol: str = Query(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9^._-]+$"),
    strategy: str = Query(default="weekly_macd_kdj"),
    years: int = Query(default=4, ge=2, le=8),
    simulations: int = Query(default=1000, ge=100, le=5000),
    target_date: date | None = Query(default=None, alias="date"),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    _check_strategy(strategy)
    try:
        return build_monte_carlo(
            symbol.upper(), strategy, years, target_date or date.today(),
            simulations, provider,
        )
    except ResearchUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/history/signals", response_model=SignalHistoryResponse)
def signal_history(
    days: int = Query(default=90, ge=1, le=365),
    symbol: str | None = Query(default=None, pattern=r"^[A-Za-z0-9^._-]{1,20}$"),
    strategy: str | None = None,
    action: Literal[
        "open_long", "open_short", "close_long", "close_short",
        "legacy_buy", "legacy_sell", "hold",
    ] | None = None,
    only_active: bool = True,
    limit: int = Query(default=200, ge=1, le=1000),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    if strategy is not None:
        _check_strategy(strategy)
    return build_signal_history(cache, days, symbol.upper() if symbol else None,
                                strategy, action, only_active, limit)


@app.get("/api/v1/history/decisions", response_model=DecisionHistoryResponse)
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


@app.get("/api/v1/history/alerts", response_model=AlertHistoryResponse)
def alert_history(
    days: int = Query(default=30, ge=1, le=365),
    alert_type: str | None = Query(default=None, pattern=r"^[a-z_]{1,40}$"),
    limit: int = Query(default=200, ge=1, le=1000),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    return build_alert_history(cache, days, alert_type, limit)


@app.get("/api/v1/operations", response_model=OperationsResponse)
def operations(
    target_date: date | None = Query(default=None, alias="date"),
    source_health_days: int = Query(default=7, ge=1, le=90),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
    cache: CacheManager = Depends(get_cache),
) -> dict:
    return build_operations(config, target_date or date.today(), provider, cache,
                            source_health_days)


@app.get("/api/v1/config", response_model=ConfigurationResponse)
def configuration(config: dict = Depends(get_config)) -> dict:
    return {
        "revision": actions.revision(config),
        "watchlist": config.get("watchlist", []),
        "strategy_names": list(STRATEGY_MAP),
        "strategy_params": config.get("strategy", {}),
        "settings": {key: config[key] for key in (
            "scanner", "orphan", "market_state", "risk", "alerts",
        ) if key in config},
    }


@app.get("/api/v1/decision-cards", response_model=DecisionCardsResponse)
def decision_cards() -> dict:
    files = []
    for suffix in _CARD_MIME:
        path = _CARD_DIR / f"{_CARD_STEM}.{suffix}"
        available = path.is_file()
        files.append({
            "format": suffix, "name": path.name, "available": available,
            "size_bytes": path.stat().st_size if available else None,
            "url": f"/api/v1/decision-cards/{suffix}" if available else None,
        })
    return {"files": files}


@app.get("/api/v1/decision-cards/{format}")
def decision_card_file(format: Literal["html", "pdf", "zip"]) -> FileResponse:
    path = _CARD_DIR / f"{_CARD_STEM}.{format}"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="决策卡文件不存在")
    return FileResponse(
        path, media_type=_CARD_MIME[format], filename=path.name,
        content_disposition_type="inline" if format == "html" else "attachment",
    )


@app.get("/api/v1/decision-summary", response_model=DecisionSummaryResponse)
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


@app.post("/api/v1/config/watchlist", dependencies=[Depends(actions.require_local)])
def update_watchlist(change: actions.WatchlistChange):
    actions.change_watchlist(change)
    return {"message": "观察列表已保存"}


@app.post("/api/v1/risk-report/send", dependencies=[Depends(actions.require_local)])
def send_report(body: actions.Confirmation):
    actions.send_report(body.token)
    return {"message": "已推送到飞书"}


@app.post("/api/v1/decision-summary/snapshot", dependencies=[Depends(actions.require_local)])
def save_snapshot(body: actions.Confirmation, cache: CacheManager = Depends(get_cache)):
    day, snapshot = actions.consume("snapshot", body.token)
    cache.save_risk_snapshot(day, snapshot)
    return {"message": f"已保存 {day} 风险快照"}


@app.get("/api/v1/research/strategy-comparison", response_model=StrategyComparisonResponse)
def strategy_comparison(
    symbol: str = Query(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9^._-]+$"),
    strategy: list[str] = Query(default=[
        "weekly_macd_kdj", "turtle_trading", "enhanced_macd",
        "donchian_breakout", "bollinger_mean_reversion",
    ]),
    years: int = Query(default=4, ge=1, le=10),
    target_date: date | None = Query(default=None, alias="date"),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    if not strategy or len(strategy) > 10:
        raise HTTPException(status_code=422, detail="strategy 至少 1 个，最多 10 个")
    for name in strategy:
        _check_strategy(name)
    return build_strategy_comparison(
        symbol.upper(), list(dict.fromkeys(strategy)), years,
        target_date or date.today(), provider,
    )


@app.get("/api/v1/kill-switch/status", response_model=KillSwitchStatusResponse)
def kill_switch_status(cache: CacheManager = Depends(get_cache)) -> dict:
    return build_kill_switch_status(cache)


def mount_dashboard(application: FastAPI, dist: Path) -> None:
    """Serve only compiled assets and known UI routes, never the project tree."""
    index = dist / "index.html"
    if not index.is_file() or not (dist / "assets").is_dir():
        return
    application.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    def frontend():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    for route in ("/", "/settings", "/research", "/performance", "/risk",
                  "/research/{view}", "/performance/{view}", "/risk/{view}"):
        application.add_api_route(route, frontend, methods=["GET"], include_in_schema=False)


mount_dashboard(app, Path(__file__).resolve().parents[1] / "frontend" / "dist")
