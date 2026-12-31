from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from api.book_setup import local_setup
from api.dependencies import private_response
from api.schemas.briefing_settings import Action

from api.dependencies import get_cache, get_config
from api.schemas.settings import ConfigurationResponse
from api.services import local_actions as actions
from strategy import STRATEGY_MAP

router = APIRouter()


def local_owner(request: Request, response: Response):
    private_response(response)
    if not local_setup(request) or getattr(request.state, "dashboard_role", None) != "owner":
        raise HTTPException(403, "请从本机工作台以所有者身份登录")


@router.get("/config/briefing-sync", dependencies=[Depends(local_owner)])
def briefing_settings():
    from api.services import briefing_settings as service
    try:
        return service.status()
    except Exception:
        raise HTTPException(503, "无法解密配置，请使用原 Windows 用户或检查本机存储") from None


@router.post("/config/briefing-sync", dependencies=[Depends(local_owner), Depends(actions.require_local)])
async def briefing_action(request: Request):
    from api.services import briefing_settings as service
    # Avoid reflecting any submitted secrets in FastAPI validation errors.
    try:
        body = Action.model_validate_json(await request.body())
    except ValueError:
        raise HTTPException(422, "请检查仓库、来源链接和同步时间格式") from None
    return await run_in_threadpool(service.process, body, request.headers["authorization"])


@router.get("/config", response_model=ConfigurationResponse)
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


@router.get("/config/watchlist/trends")
def watchlist_trends(config: dict = Depends(get_config), cache=Depends(get_cache)) -> dict[str, list[tuple[str, float]]]:
    symbols = [item["symbol"] for item in config.get("watchlist", [])]
    return cache.recent_closes(symbols, date.today())


@router.post("/config/watchlist", dependencies=[Depends(actions.require_local)])
def update_watchlist(request: Request, change: actions.WatchlistChange, cache=Depends(get_cache)):
    actions.change_watchlist(change, cache, getattr(request.app.state, "accounts_db", None))
    return {"message": "观察列表已保存"}
