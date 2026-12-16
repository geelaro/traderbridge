"""Owner-only endpoints for explicitly enabled local account books."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from api.schemas.accounts import ImportFile, ManualRow, Registration, UndoBatch
from api.services import accounts, holdings, local_actions
from data.holdings import LedgerConflict
from utils.env import load_toml

router = APIRouter(prefix="/accounts")
local = [Depends(local_actions.require_local)]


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
def overview(symbol: str | None = Query(None, min_length=1, max_length=32), path=Depends(owner_book)):
    result = accounts.overview(path, symbol.strip().upper() if symbol else None)
    assets = holdings.instruments(load_toml(local_actions.WATCHLIST))
    result["assets"] = {row["symbol"]: holdings.asset_for(assets, row["symbol"])
                        for row in result["balances"]}
    return result


@router.post("", dependencies=local)
def register(body: Registration, path=Depends(owner_book)):
    return accounts.register(path, body)


@router.post("/{account}/preview", dependencies=local)
def preview(account: str, body: ImportFile | ManualRow, path=Depends(owner_book)):
    return accounts.preview(path, account, body)


@router.post("/{account}/confirm", dependencies=local)
def confirm(account: str, body: local_actions.Confirmation, path=Depends(owner_book)):
    return accounts.confirm(path, account, body.token)


@router.post("/{account}/undo", dependencies=local)
def undo(account: str, body: UndoBatch, path=Depends(owner_book)):
    return accounts.undo(path, account, body)
