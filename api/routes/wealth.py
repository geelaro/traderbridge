"""Owner-only funds, performance, valuation and risk budget routes."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query

from api.dependencies import get_cache, get_config, local_write, owner_book
from api.schemas.accounts import FundEntry, UndoFund
from api.schemas.budget import Change
from api.schemas.exposure import Exposure, RiskExposure
from api.schemas.stress import Scenario, Decision as StressDecision
from api.schemas.wealth import Proposal
from api.schemas.vix import Simulation
from api.services import risk_contribution, vix
from api.services import budget, exposure, funds, local_actions, portfolio_performance, stress, wealth

router = APIRouter()


@router.get("/funds")
def fund_overview(path=Depends(owner_book)):
    return funds.overview(path)


@router.get("/funds/assets")
def fund_assets(path=Depends(owner_book), config=Depends(get_config), cache=Depends(get_cache)):
    return funds.assets(path, config, cache)


@router.post("/funds/preview", dependencies=local_write)
def fund_preview(body: FundEntry, path=Depends(owner_book)):
    return funds.preview(path, body)


@router.post("/funds/confirm", dependencies=local_write)
def fund_confirm(body: local_actions.Confirmation, path=Depends(owner_book)):
    return funds.confirm(path, body.token)


@router.post("/funds/undo", dependencies=local_write)
def fund_undo(body: UndoFund, path=Depends(owner_book)):
    return funds.undo(path, body)


@router.get("/performance")
def portfolio_report(benchmark: Literal["SPY", "QQQ", "SMH"] = "SPY", start: date | None = None,
                     end: date | None = None, path=Depends(owner_book), cache=Depends(get_cache)):
    return portfolio_performance.report(path, cache.db_path, benchmark, start, end)


@router.post("/wealth/risk-contribution/exposure", dependencies=local_write)
def underlying_risk(body: RiskExposure, path=Depends(owner_book), cache=Depends(get_cache)):
    return risk_contribution.report(path, cache.db_path, disclosure=body)


@router.get("/wealth/vix")
def vix_overview(path=Depends(owner_book), cache=Depends(get_cache)):
    return vix.overview(path, cache.db_path)


@router.post("/wealth/vix/simulate", dependencies=local_write)
def vix_scenario(body: Simulation, path=Depends(owner_book), cache=Depends(get_cache)):
    return vix.simulate(path, cache.db_path, body)


@router.get("/wealth/risk-contribution")
def contributions(path=Depends(owner_book), cache=Depends(get_cache)):
    return risk_contribution.report(path, cache.db_path)


@router.get("/wealth")
def wealth_overview(version: int | None = Query(None, ge=1), automatic: bool = False,
                    path=Depends(owner_book), cache=Depends(get_cache)):
    if automatic and version is None:
        return wealth.automatic(path, cache.db_path)
    return wealth.overview(path, version)


@router.post("/wealth/preview", dependencies=local_write)
def wealth_preview(body: Proposal, path=Depends(owner_book)):
    return wealth.preview(path, body)


@router.post("/wealth/confirm", dependencies=local_write)
def wealth_confirm(body: local_actions.Confirmation, path=Depends(owner_book)):
    return wealth.confirm(path, body.token)


@router.get("/budget")
def budget_overview(version: int | None = Query(None, ge=1), path=Depends(owner_book)):
    return budget.overview(path, version)


@router.post("/budget/preview", dependencies=local_write)
def budget_preview(body: Change, path=Depends(owner_book)):
    return budget.preview(path, body)


@router.post("/budget/confirm", dependencies=local_write)
def budget_confirm(body: local_actions.Confirmation, path=Depends(owner_book)):
    return budget.confirm(path, body.token)


@router.post("/wealth/exposure", dependencies=local_write)
def exposure_preview(body: Exposure, path=Depends(owner_book)):
    return exposure.preview(path, body)


@router.get("/wealth/stress")
def stress_history(version: int = Query(ge=1, le=2**53-1), path=Depends(owner_book)):
    return stress.history(path, version)


@router.post("/wealth/stress/preview", dependencies=local_write)
def stress_preview(body: Scenario, path=Depends(owner_book)):
    return stress.preview(path, body)


@router.post("/wealth/stress/confirm", dependencies=local_write)
def stress_confirm(body: StressDecision, path=Depends(owner_book)):
    return stress.confirm(path, body)
