"""Account setup, ledger entries, positions and valuation."""

from datetime import date

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import SecretStr

from api.dependencies import get_cache, get_config, get_provider, local_write, owner_book
from api.routes import decisions, simulation, wealth
from api.schemas.accounts import Assignment, ImportFile, ManualRow, Registration, UndoBatch
from api.schemas.holdings import CurrentReport, IntradayChange, Review as CycleReview
from api.services import account_transfer, account_valuation, accounts, cycle_reviews, holdings, intraday, local_actions
from utils.env import load_toml

router = APIRouter(prefix="/accounts")
# Register fixed paths before /{account}/preview, /confirm and /undo.
router.include_router(wealth.router)
router.include_router(decisions.router)
router.include_router(simulation.router)


@router.post("/setup", dependencies=local_write)
def setup_owner(request: Request, password: SecretStr = Body(embed=True)):
    request.app.state.owner_setup.configure(request, password.get_secret_value())
    return {"message": "已启用券商账户，请用 owner 登录"}


@router.get("")
def overview(symbol: str | None = Query(None, min_length=1, max_length=32),
             current: bool = False, path=Depends(owner_book)):
    result = accounts.overview(path, symbol.strip().upper() if symbol else None, current=current)
    assets = holdings.instruments(load_toml(local_actions.WATCHLIST))
    result["assets"] = {row["symbol"]: holdings.asset_for(assets, row["symbol"])
                        for row in result["balances"]}
    return result


@router.post("", dependencies=local_write)
def register(body: Registration, path=Depends(owner_book)):
    return accounts.register(path, body)


@router.post("/assign", dependencies=local_write)
def assign(body: Assignment, path=Depends(owner_book), cache=Depends(get_cache)):
    return account_transfer.transfer(path, cache, body.account, body.symbol, body.token)


@router.post("/{account}/preview", dependencies=local_write)
def preview(account: str, body: ImportFile | ManualRow, path=Depends(owner_book)):
    return accounts.preview(path, account, body)


@router.post("/{account}/confirm", dependencies=local_write)
def confirm(account: str, body: local_actions.Confirmation, path=Depends(owner_book)):
    return accounts.confirm(path, account, body.token)


@router.post("/{account}/undo", dependencies=local_write)
def undo(account: str, body: UndoBatch, path=Depends(owner_book)):
    return accounts.undo(path, account, body)


@router.get("/{account}/cycles")
def account_cycles(account: str, day: date, path=Depends(owner_book),
                   config=Depends(get_config), provider=Depends(get_provider)):
    return cycle_reviews.account_book(path, account, config, day, provider)


@router.post("/{account}/cycles", dependencies=local_write)
def record_cycle(account: str, change: CycleReview, path=Depends(owner_book)):
    cycle_reviews.save_account(path, account, change)
    return {"message": "已保存分户复盘"}


@router.post("/{account}/intraday", dependencies=local_write)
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
