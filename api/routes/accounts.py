"""Local setup and owner-only endpoints for broker accounts."""

import sqlite3
from datetime import date
from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, Request, Response
from pydantic import SecretStr

from api.dependencies import get_cache, get_config, get_provider
from api.schemas.holdings import CurrentReport, IntradayChange, Review as CycleReview
from api.services import cycle_reviews, intraday
from api.schemas.decisions import Confirm, Decision, Horizon, SizeRequest
from api.schemas.sim_plans import Observation, Terms
from api.schemas.opportunity_reviews import Review
from api.services import opportunity_reviews
from api.schemas.sim_orders import Fill, Order, Reduction, Unmatched
from api.services import portfolio_performance, comparison, decisions, position_size, sim_orders, sim_plans
from api.schemas.accounts import Assignment, FundEntry, ImportFile, ManualRow, Registration, UndoBatch, UndoFund
from api.schemas.budget import Change
from api.schemas import journal as journal_schema
from api.services import journal
from api.schemas.wealth import Proposal
from api.schemas.exposure import Exposure
from api.schemas.stress import Scenario, Decision as StressDecision
from api.services import stress
from api.services import exposure
from api.services import account_transfer, account_valuation, accounts, budget, funds, holdings, local_actions, wealth
from data.holdings import LedgerConflict
from utils.env import load_toml

router = APIRouter(prefix="/accounts")
local = [Depends(local_actions.require_local)]


@router.post("/setup", dependencies=local)
def setup_owner(request: Request, password: SecretStr = Body(embed=True)):
    request.app.state.owner_setup.configure(request, password.get_secret_value())
    return {"message": "已启用券商账户，请用 owner 登录"}


def owner_book(request: Request, response: Response):
    if getattr(request.state, "dashboard_role", None) != "owner":
        raise HTTPException(403, "分户账本仅限已登录的所有者")
    response.headers["Cache-Control"] = "private, no-store"
    try:
        yield request.app.state.accounts_db
    except LedgerConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(409, "分户账本不可用，请检查文件和权限") from exc


@router.get("")
def overview(symbol: str | None = Query(None, min_length=1, max_length=32),
             current: bool = False, path=Depends(owner_book)):
    result = accounts.overview(path, symbol.strip().upper() if symbol else None, current=current)
    assets = holdings.instruments(load_toml(local_actions.WATCHLIST))
    result["assets"] = {row["symbol"]: holdings.asset_for(assets, row["symbol"])
                        for row in result["balances"]}
    return result


@router.post("", dependencies=local)
def register(body: Registration, path=Depends(owner_book)):
    return accounts.register(path, body)


@router.post("/assign", dependencies=local)
def assign(body: Assignment, path=Depends(owner_book), cache=Depends(get_cache)):
    return account_transfer.transfer(path, cache, body.account, body.symbol, body.token)


@router.get("/funds")
def fund_overview(path=Depends(owner_book)):
    return funds.overview(path)


@router.get("/funds/assets")
def fund_assets(path=Depends(owner_book), config=Depends(get_config), cache=Depends(get_cache)):
    return funds.assets(path, config, cache)


@router.post("/funds/preview", dependencies=local)
def fund_preview(body: FundEntry, path=Depends(owner_book)):
    return funds.preview(path, body)


@router.post("/funds/confirm", dependencies=local)
def fund_confirm(body: local_actions.Confirmation, path=Depends(owner_book)):
    return funds.confirm(path, body.token)


@router.post("/funds/undo", dependencies=local)
def fund_undo(body: UndoFund, path=Depends(owner_book)):
    return funds.undo(path, body)


@router.get("/performance")
def portfolio_report(benchmark: Literal["SPY", "QQQ", "SMH"] = "SPY", start: date | None = None,
                     end: date | None = None, path=Depends(owner_book), cache=Depends(get_cache)):
    return portfolio_performance.report(path, cache.db_path, benchmark, start, end)


@router.get("/wealth")
def wealth_overview(version: int | None = Query(None, ge=1), automatic: bool = False,
                    path=Depends(owner_book), cache=Depends(get_cache)):
    if automatic and version is None:
        return wealth.automatic(path, cache.db_path)
    return wealth.overview(path, version)


@router.post("/wealth/preview", dependencies=local)
def wealth_preview(body: Proposal, path=Depends(owner_book)):
    return wealth.preview(path, body)


@router.post("/wealth/confirm", dependencies=local)
def wealth_confirm(body: local_actions.Confirmation, path=Depends(owner_book)):
    return wealth.confirm(path, body.token)


@router.get("/budget")
def budget_overview(version: int | None = Query(None, ge=1), path=Depends(owner_book)):
    return budget.overview(path, version)


@router.post("/budget/preview", dependencies=local)
def budget_preview(body: Change, path=Depends(owner_book)):
    return budget.preview(path, body)


@router.post("/budget/confirm", dependencies=local)
def budget_confirm(body: local_actions.Confirmation, path=Depends(owner_book)):
    return budget.confirm(path, body.token)


@router.get("/decisions/comparison")
def compare_opportunities(path=Depends(owner_book), cache=Depends(get_cache)):
    return comparison.board(path, cache.db_path)


@router.get("/decisions")
def decision_board(asset_id: str, horizon: Horizon, path=Depends(owner_book), cache=Depends(get_cache)):
    return decisions.board(path, cache.db_path, asset_id, horizon)


@router.post("/decisions/size", dependencies=local)
def size_decision(body: SizeRequest, path=Depends(owner_book), cache=Depends(get_cache)):
    return position_size.preview(path, cache.db_path, body)


@router.post("/decisions/preview", dependencies=local)
def preview_decision(body: Decision, path=Depends(owner_book), cache=Depends(get_cache)):
    return decisions.preview(path, cache.db_path, body)


@router.post("/decisions/confirm", dependencies=local)
def confirm_decision(body: Confirm, path=Depends(owner_book), cache=Depends(get_cache)):
    return decisions.confirm(path, cache.db_path, body)


@router.get("/opportunity-reviews")
def review_board(day: date | None = None, path=Depends(owner_book), cache=Depends(get_cache)):
    return opportunity_reviews.board(path, cache.db_path, day)


@router.post("/opportunity-reviews/preview", dependencies=local)
def preview_review(body: Review, path=Depends(owner_book), cache=Depends(get_cache)):
    return opportunity_reviews.preview(path, cache.db_path, body)


@router.post("/opportunity-reviews/confirm", dependencies=local)
def confirm_review(body: local_actions.Confirmation, path=Depends(owner_book), cache=Depends(get_cache)):
    return opportunity_reviews.confirm(path, cache.db_path, body.token)


@router.get("/sim-orders")
def simulated_orders(path=Depends(owner_book)):
    return sim_orders.overview(path)


@router.post("/sim-orders/preview", dependencies=local)
def preview_sim_order(body: Order | Fill | Reduction | Unmatched, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_orders.preview(path, cache.db_path, body)


@router.post("/sim-orders/confirm", dependencies=local)
def confirm_sim_order(body: local_actions.Confirmation, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_orders.confirm(path, cache.db_path, body.token)


@router.get("/sim-plans")
def simulation_history(decision_id: int = Query(ge=1), path=Depends(owner_book)):
    return sim_plans.history(path, decision_id)


@router.get("/sim-plans/notices")
def simulation_notice_feed(after: int = Query(0, ge=0, le=2**63-1),
                           through: int | None = Query(None, ge=0, le=2**63-1),
                           limit: int = Query(100, ge=1, le=500), path=Depends(owner_book)):
    return sim_plans.notice_feed(path, after, through, limit)


@router.get("/sim-plans/{plan_id}/notices")
def simulation_notices(plan_id: int = Path(ge=1, le=2**63-1),
                       after: int = Query(0, ge=0, le=2**63-1),
                       through: int | None = Query(None, ge=1, le=2**63-1), path=Depends(owner_book)):
    return sim_plans.notices(path, plan_id, after, through)


@router.post("/sim-plans/preview", dependencies=local)
def preview_plan(body: Terms, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_plans.preview(path, cache.db_path, body)


@router.post("/sim-plans/confirm", dependencies=local)
def confirm_plan(body: local_actions.Confirmation, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_plans.confirm(path, cache.db_path, body.token)


@router.post("/sim-plans/{plan_id}/check", dependencies=local)
def check_plan(plan_id: int, body: Observation, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_plans.check(path, cache.db_path, plan_id, body)


@router.get("/journal")
def journal_board(path=Depends(owner_book)):
    return journal.board(path)


@router.get("/journal/report")
def journal_report(period: Literal["week", "month", "quarter", "year"], day: date | None = None,
                   path=Depends(owner_book)):
    return journal.report(path, period, day)


@router.post("/journal/preview", dependencies=local)
def preview_journal(body: journal_schema.Diary | journal_schema.Rule, path=Depends(owner_book)):
    return journal.preview(path, body)


@router.post("/journal/confirm", dependencies=local)
def confirm_journal(body: journal_schema.Confirmation, path=Depends(owner_book)):
    return journal.confirm(path, body)


@router.post("/{account}/preview", dependencies=local)
def preview(account: str, body: ImportFile | ManualRow, path=Depends(owner_book)):
    return accounts.preview(path, account, body)


@router.post("/{account}/confirm", dependencies=local)
def confirm(account: str, body: local_actions.Confirmation, path=Depends(owner_book)):
    return accounts.confirm(path, account, body.token)


@router.post("/{account}/undo", dependencies=local)
def undo(account: str, body: UndoBatch, path=Depends(owner_book)):
    return accounts.undo(path, account, body)


@router.post("/wealth/exposure", dependencies=local)
def exposure_preview(body: Exposure, path=Depends(owner_book)):
    return exposure.preview(path, body)


@router.get("/wealth/stress")
def stress_history(version: int = Query(ge=1, le=2**53-1), path=Depends(owner_book)):
    return stress.history(path, version)


@router.post("/wealth/stress/preview", dependencies=local)
def stress_preview(body: Scenario, path=Depends(owner_book)):
    return stress.preview(path, body)


@router.post("/wealth/stress/confirm", dependencies=local)
def stress_confirm(body: StressDecision, path=Depends(owner_book)):
    return stress.confirm(path, body)


@router.get("/{account}/cycles")
def account_cycles(account: str, day: date, path=Depends(owner_book),
                   config=Depends(get_config), provider=Depends(get_provider)):
    return cycle_reviews.account_book(path, account, config, day, provider)


@router.post("/{account}/cycles", dependencies=local)
def record_cycle(account: str, change: CycleReview, path=Depends(owner_book)):
    cycle_reviews.save_account(path, account, change)
    return {"message": "已保存分户复盘"}


@router.post("/{account}/intraday", dependencies=local)
def adjust_pairs(account: str, body: IntradayChange, path=Depends(owner_book), config=Depends(get_config)):
    return intraday.adjust(path, config, body, account=account)


@router.get("/{account}/current", response_model=CurrentReport)
def account_current(account: str, path=Depends(owner_book), config=Depends(get_config), provider=Depends(get_provider)):
    return accounts.current(path, account, config, provider)


@router.get("/valuation")
def portfolio_valuation(path=Depends(owner_book), config=Depends(get_config), provider=Depends(get_provider),
                        cache=Depends(get_cache)):
    return account_valuation.report(path, config, provider, cache_path=cache.db_path)


@router.get("/{account}/flows")
def account_flows(account: str, symbol: str = Query(min_length=1, max_length=32),
                  page: int = Query(default=1, ge=1), cancelled: bool = False,
                  current: bool = False, path=Depends(owner_book)):
    return accounts.flows(path, account, symbol.strip().upper(), page, cancelled, current=current)
