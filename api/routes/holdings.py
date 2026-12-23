from datetime import date
from typing import Annotated

from fastapi import HTTPException, APIRouter, Body, Depends, Request, Response

from api.dependencies import get_cache, get_config, get_provider
from api.schemas.holdings import Correction, CurrentReport, CycleReport, DirectoryItem, Entry, Holdings, IntradayChange, Quote, Undo, Valuation
from api.services import holdings, intraday, local_actions

router = APIRouter()


@router.get("/holdings/assets", response_model=list[DirectoryItem])
def assets(day: date | None = None, config=Depends(get_config)):
    return list(holdings.instruments(config, day).values())


@router.get("/holdings", response_model=Holdings)
def portfolio(request: Request, response: Response, config=Depends(get_config), cache=Depends(get_cache)):
    response.headers["Cache-Control"] = "private, no-store"
    setup = getattr(request.app.state, "owner_setup", None)
    return {**holdings.overview(config, cache, writable=getattr(request.state, "dashboard_role", None) != "reader"),
            "sandbox_imports": hasattr(request.app.state, "import_root"),
            "account_setup": bool(setup and setup.available(request)),
            "account_books": (hasattr(request.app.state, "accounts_db")
                              and getattr(request.state, "dashboard_role", None) == "owner")}


@router.post("/holdings", dependencies=[Depends(local_actions.require_local)])
def record(request: Request, change: Annotated[Entry | Undo, Body(discriminator="kind")], cache=Depends(get_cache)):
    holdings.save(change, cache, accounts_db=getattr(request.app.state, "accounts_db", None))
    return {"message": "已撤销记录" if change.kind == "undo" else "已保存持仓记录"}


@router.post("/holdings/correct", dependencies=[Depends(local_actions.require_local)])
def correct(request: Request, change: Correction, cache=Depends(get_cache)):
    holdings.save(change, cache, correcting=True, accounts_db=getattr(request.app.state, "accounts_db", None))
    return {"message": "流水已修改，持仓已重新计算"}


@router.get("/holdings/valuation", response_model=Valuation)
def valuation(response: Response, config=Depends(get_config), cache=Depends(get_cache),
              provider=Depends(get_provider)):
    response.headers["Cache-Control"] = "private, no-store"
    return holdings.valuation(config, cache, provider)


@router.get("/holdings/quotes", response_model=dict[str, Quote])
def quotes(response: Response, config=Depends(get_config), cache=Depends(get_cache),
           provider=Depends(get_provider)):
    response.headers["Cache-Control"] = "private, no-store"
    return holdings.quotes(config, cache, provider)


@router.get("/holdings/intraday")
def intraday_board(request: Request, response: Response, symbol: str | None = None,
                   current: bool = False, cycle_id: int | None = None,
                   config=Depends(get_config), cache=Depends(get_cache)):
    response.headers["Cache-Control"] = "private, no-store"
    return intraday.board(cache.db_path, config, symbol, getattr(request.state, "dashboard_role", None) != "reader",
                          current=current, cycle_id=cycle_id)


@router.post("/holdings/intraday", dependencies=[Depends(local_actions.require_local)])
def intraday_adjust(request: Request, body: IntradayChange, config=Depends(get_config), cache=Depends(get_cache)):
    if body.symbol in local_actions.assigned(getattr(request.app.state, "accounts_db", None)):
        raise HTTPException(409, "此标的已归户，请切换到券商账户调整配对")
    return intraday.adjust(cache.db_path, config, body)


@router.get("/holdings/cycles", response_model=CycleReport)
def cycles(response: Response, day: date | None = None, config=Depends(get_config),
           cache=Depends(get_cache), provider=Depends(get_provider)):
    response.headers["Cache-Control"] = "private, no-store"
    return holdings.cycles(config, cache, provider, day)


@router.get("/holdings/current", response_model=CurrentReport)
def current(response: Response, config=Depends(get_config), cache=Depends(get_cache),
            provider=Depends(get_provider)):
    response.headers["Cache-Control"] = "private, no-store"
    return holdings.cycles(config, cache, provider, None, current=True)
