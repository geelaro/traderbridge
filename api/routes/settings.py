from __future__ import annotations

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


@router.post("/config/watchlist", dependencies=[Depends(actions.require_local)])
def update_watchlist(request: Request, change: actions.WatchlistChange, cache=Depends(get_cache)):
    actions.change_watchlist(change, cache, getattr(request.app.state, "accounts_db", None))
    return {"message": "观察列表已保存"}
