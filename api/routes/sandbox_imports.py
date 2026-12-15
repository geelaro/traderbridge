"""Mounted by scripts/sandbox_api.py only."""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from api.services import local_actions, sandbox_imports

router = APIRouter(prefix="/sandbox")
ACCOUNT = "/accounts/{account}"
local = [Depends(local_actions.require_local)]


class FileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=128000)


class UndoBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(ge=0)


def account_path(account: Literal["A", "B"], request: Request):
    return request.app.state.import_root / f"sample-{account}.db"


@router.get("/reconciliation")
def reconciliation(request: Request, response: Response,
                   symbol: str | None = Query(default=None, min_length=1, max_length=32)):
    response.headers["Cache-Control"] = "private, no-store"
    paths = {key: account_path(key, request) for key in ("A", "B")}
    return sandbox_imports.reconcile(paths, symbol.strip().upper() if symbol else None)


@router.get(ACCOUNT)
def book(response: Response, path=Depends(account_path)):
    response.headers["Cache-Control"] = "private, no-store"
    return sandbox_imports.account_book(path)


@router.post(ACCOUNT + "/preview", dependencies=local)
def preview(body: FileBody, path=Depends(account_path)):
    return sandbox_imports.preview(path, body.text)


@router.post(ACCOUNT + "/confirm", dependencies=local)
def confirm(body: local_actions.Confirmation, path=Depends(account_path)):
    return sandbox_imports.confirm(path, body.token)


@router.post(ACCOUNT + "/undo", dependencies=local)
def undo(body: UndoBatch, path=Depends(account_path)):
    sandbox_imports.undo(path, body.batch, body.revision)
    return {"message": "已撤销整批流水"}
