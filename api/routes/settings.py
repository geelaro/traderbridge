from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from api.book_setup import local_setup
from api import r18_scheduler as collector
from api.dependencies import private_response
from api.schemas.briefing_settings import Action

from api.dependencies import get_cache, get_config
from api.schemas.settings import ConfigurationResponse
from api.schemas.research_validation import ObservationConfirm, ObservationPreview
from api.services import r18_review
from api.services import local_actions as actions
from strategy import STRATEGY_MAP

router = APIRouter()


def local_owner(request: Request, response: Response):
    private_response(response)
    if not local_setup(request) or getattr(request.state, "dashboard_role", None) != "owner":
        raise HTTPException(403, "请从本机工作台以所有者身份登录")


class CollectionAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["enable", "disable", "collect"]
    revision: str = Field(max_length=32)


@router.get("/config/r18", dependencies=[Depends(local_owner)])
def collection_status(request: Request):
    try:
        worker = getattr(request.app.state, "r18", None)
        return collector.status(bool(worker and not worker[0].is_set()))
    except Exception:
        raise HTTPException(503, "无法读取 R18 采集配置") from None


@router.post("/config/r18", dependencies=[Depends(local_owner), Depends(actions.require_local)])
async def collection_action(body: CollectionAction, request: Request):
    worker = getattr(request.app.state, "r18", None)
    if body.action != "disable" and (not worker or worker[0].is_set() or not collector.available()):
        raise HTTPException(409, "当前后端未启动采集服务")
    try:
        if body.action == "collect":
            await run_in_threadpool(collector.execute, worker[0], manual=True, revision=body.revision)
        else:
            await run_in_threadpool(collector.configure, body.action == "enable", body.revision)
            if worker:
                worker[1].set()
        return await run_in_threadpool(collection_status, request)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "采集操作未完成，请核对研究库及本机存储") from None


_review_access = [Depends(local_owner), Depends(actions.require_local)]


@router.post("/config/r18/preview", dependencies=_review_access)
def preview_observation(body: ObservationPreview):
    try:
        return r18_review.preview(body)
    except HTTPException:
        raise
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError):
        raise HTTPException(422, "请核对连续交易日、情景、金额、信号与观测时间及双源回执") from None
    except Exception:
        raise HTTPException(503, "无法预览，请检查研究库和行情档案") from None


@router.post("/config/r18/confirm", dependencies=_review_access)
def confirm_observation(body: ObservationConfirm):
    if not body.verified:
        raise HTTPException(422, "请先核实观测来源、价格与批准信息")
    try:
        return r18_review.confirm(body.token)
    except HTTPException:
        raise
    except ValueError:
        raise HTTPException(409, "研究版本或时点档案已变化，请重新预览") from None
    except Exception:
        raise HTTPException(503, "确认结果未知，请刷新核对已确认日期") from None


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
