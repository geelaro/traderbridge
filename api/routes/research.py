from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import Request, Response, APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import AwareDatetime

from api.schemas.opportunities import Opportunity
from api.services import cycle_reviews, opportunities
from api.services import company
from api.dependencies import get_cache, get_config, get_provider
from api.schemas.research import (
    ResearchCatalog,
    SingleBacktestResponse,
    PortfolioBacktestResponse,
    ForwardReturnsResponse,
    BrinsonResponse,
    FactorAttributionResponse,
    HistoricalAnalogResponse,
    MonteCarloResponse,
    SignalHistoryResponse,
    DecisionCardsResponse,
    CardValuationsResponse,
    StrategyComparisonResponse,
)
from api.schemas import briefing_reviews as review_schema, briefings as briefs, evidence as evidence_schema
from api.services import briefing_reviews, briefings, evidence, reviews, local_actions
from api.schemas.holdings import Review, ReviewBook
from api.services.audit import build_signal_history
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
from data import DataProvider
from data.cache import CacheManager
from data.research_catalog import research_catalog
from strategy import STRATEGY_MAP

router = APIRouter()


def private_research(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


@router.get("/research/briefings", response_model=briefs.History, dependencies=[Depends(private_research)])
def briefing_history(request: Request, day: date, cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    return briefings.history(cache.db_path, day, writable)


@router.get("/research/briefings/edition", response_model=briefs.Edition, dependencies=[Depends(private_research)])
def briefing_edition(day: date, slot: briefs.Slot, version: int = Query(ge=1), cache=Depends(get_cache)):
    return briefings.edition(cache.db_path, day, slot, version)


_research_write = [Depends(private_research), Depends(local_actions.require_local)]


@router.post("/research/briefings/preview", response_model=briefs.Preview, dependencies=_research_write)
def preview_briefing(body: briefs.BriefingImport, cache=Depends(get_cache)):
    return briefings.preview(cache.db_path, body)


@router.post("/research/briefings/confirm", response_model=briefs.ImportResult, dependencies=_research_write)
def confirm_briefing(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return briefings.confirm(cache.db_path, body.token)


@router.get("/research/briefings/review", dependencies=[Depends(private_research)])
def briefing_review(day: date, slot: briefs.Slot, version: int = Query(ge=1),
                    revision: int | None = Query(None, ge=1), cache=Depends(get_cache)):
    return briefing_reviews.report(cache.db_path, day, slot, version, revision)


@router.post("/research/briefings/review/preview", dependencies=_research_write)
def preview_review(body: review_schema.Proposal, cache=Depends(get_cache)):
    return briefing_reviews.preview(cache.db_path, body)


@router.post("/research/briefings/review/confirm", dependencies=_research_write)
def confirm_review(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return briefing_reviews.confirm(cache.db_path, body.token)


@router.get("/research/evidence", response_model=evidence_schema.EvidenceBoard,
            dependencies=[Depends(private_research)])
def evidence_board(request: Request, day: date,
                   minute: str | None = Query(None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$"),
                   record_id: evidence_schema.RecordId | None = None, cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    return evidence.board(cache.db_path, day, minute, record_id, writable)


@router.get("/research/evidence/alerts", dependencies=[Depends(private_research)])
def evidence_alerts(as_of: AwareDatetime | None = None, since: AwareDatetime | None = None,
                    cache=Depends(get_cache)):
    return evidence.alerts(cache.db_path, as_of, since)


@router.post("/research/evidence/preview", response_model=evidence_schema.Preview, dependencies=_research_write)
def preview_evidence(body: evidence_schema.Proposal, cache=Depends(get_cache)):
    return evidence.preview(cache.db_path, body)


@router.post("/research/evidence/confirm", response_model=evidence_schema.Saved, dependencies=_research_write)
def confirm_evidence(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return evidence.confirm(cache.db_path, body.token)


@router.get("/research/catalog", response_model=ResearchCatalog)
def catalog(target_date: date | None = Query(None, alias="date"), config: dict = Depends(get_config)):
    return research_catalog(config, target_date or date.today())


_CARD_DIR = Path(__file__).resolve().parents[2] / "docs" / "decision-cards"
_CARD_STEM = "portfolio-decision-cards"
_CARD_MIME = {"html": "text/html", "pdf": "application/pdf", "zip": "application/zip"}


def _check_strategy(name: str) -> None:
    if name not in STRATEGY_MAP:
        raise HTTPException(status_code=422, detail=f"未知策略: {name}")


@router.get("/backtest/single", response_model=SingleBacktestResponse)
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


@router.get("/backtest/portfolio", response_model=PortfolioBacktestResponse)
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


@router.get("/research/strategy-comparison", response_model=StrategyComparisonResponse)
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


@router.get("/research/forward-returns", response_model=ForwardReturnsResponse)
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


@router.get("/research/brinson", response_model=BrinsonResponse)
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


@router.get("/research/factor-attribution", response_model=FactorAttributionResponse)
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


@router.get("/research/historical-analog", response_model=HistoricalAnalogResponse)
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


@router.get("/research/monte-carlo", response_model=MonteCarloResponse)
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


@router.get("/history/signals", response_model=SignalHistoryResponse)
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


@router.get("/examples/decision-cards", response_model=DecisionCardsResponse)
def decision_cards() -> dict:
    files = []
    for suffix in _CARD_MIME:
        path = _CARD_DIR / f"{_CARD_STEM}.{suffix}"
        available = path.is_file()
        files.append({
            "format": suffix, "name": path.name, "available": available,
            "size_bytes": path.stat().st_size if available else None,
            "url": f"/api/v1/examples/decision-cards/{suffix}" if available else None,
        })
    return {"files": files}


@router.get("/decision-cards/sources", dependencies=[Depends(private_research)])
def review_sources(request: Request):
    path = getattr(request.app.state, "accounts_db", None)
    if path is None or getattr(request.state, "dashboard_role", None) != "owner":
        return {"enabled": False, "accounts": []}
    return {"enabled": True, "accounts": cycle_reviews.sources(path)}


@router.get("/decision-cards/cycles", dependencies=[Depends(private_research)])
def cycle_cards(request: Request, target_date: date | None = Query(default=None, alias="date"),
                config=Depends(get_config), cache=Depends(get_cache), provider=Depends(get_provider)):
    report = cycle_reviews.book(config, cache, target_date or date.today(), provider)
    report["writable"] = getattr(request.state, "dashboard_role", None) != "reader"
    return report


@router.get("/decision-cards", response_model=ReviewBook)
def review_cards(response: Response, target_date: date | None = Query(default=None, alias="date"),
                 config=Depends(get_config), cache=Depends(get_cache)):
    response.headers["Cache-Control"] = "private, no-store"
    return reviews.book(config, cache, target_date or date.today())


@router.post("/decision-cards", dependencies=[Depends(local_actions.require_local)])
def save_review(request: Request, change: Review, cache=Depends(get_cache)):
    if change.symbol in local_actions.assigned(getattr(request.app.state, "accounts_db", None)):
        raise HTTPException(409, "此标的已归户，请切换到券商账户复盘")
    if change.cycle_id is None:
        reviews.save(cache, change)
    else:
        cycle_reviews.save(cache, change)
    return {"message": "已保存复盘"}


@router.get("/decision-cards/valuations", response_model=CardValuationsResponse)
def valuations(response: Response, target_date: date | None = Query(default=None, alias="date"),
               config=Depends(get_config),
               provider: DataProvider = Depends(get_provider), cache=Depends(get_cache)):
    response.headers["Cache-Control"] = "private, no-store"
    return reviews.valuations(cache, target_date or date.today(), provider, config)


@router.get("/examples/decision-cards/{format}")
def decision_card_file(format: Literal["html", "pdf", "zip"]) -> FileResponse:
    path = _CARD_DIR / f"{_CARD_STEM}.{format}"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="决策卡文件不存在")
    return FileResponse(
        path, media_type=_CARD_MIME[format], filename=path.name,
        content_disposition_type="inline" if format == "html" else "attachment",
    )


@router.get("/research/focus", dependencies=[Depends(private_research)])
def research_focus(cache=Depends(get_cache)):
    return opportunities.focus(cache.db_path)


@router.get("/research/opportunities", dependencies=[Depends(private_research)])
def opportunity_board(request: Request, day: date, cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    result = opportunities.board(cache.db_path, day, writable)
    result["can_decide"] = (result["can_edit"] and getattr(request.state, "dashboard_role", None) == "owner"
                            and hasattr(request.app.state, "accounts_db"))
    return result


@router.post("/research/opportunities/preview", dependencies=_research_write)
def preview_opportunity(body: Opportunity, cache=Depends(get_cache)):
    return opportunities.preview(cache.db_path, body)


@router.post("/research/opportunities/confirm", dependencies=_research_write)
def confirm_opportunity(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return opportunities.confirm(cache.db_path, body.token)


@router.get("/research/coverage", dependencies=[Depends(private_research)])
def research_coverage(request: Request, day: date,
                      minute: str | None = Query(None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$"),
                      cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    return evidence.coverage(cache.db_path, day, minute, writable)


@router.get("/research/company", dependencies=[Depends(private_research)])
def company_report(request: Request, day: date, asset_id: str,
                   benchmark: Literal["SPY", "QQQ", "VGT", "SMH"] = "SPY",
                   period: str | None = Query(None, min_length=1, max_length=100),
                   minute: str | None = Query(None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$"),
                   cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    return company.report(cache.db_path, day, minute, asset_id, period, benchmark, writable)
