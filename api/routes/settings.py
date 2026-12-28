from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Request

from api.dependencies import get_cache, get_config
from api.schemas.settings import ConfigurationResponse
from api.services import local_actions as actions
from strategy import STRATEGY_MAP

router = APIRouter()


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
