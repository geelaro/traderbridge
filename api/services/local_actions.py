"""Explicit local dashboard writes. No trading or broker dependencies."""

from collections import OrderedDict
from contextlib import contextmanager
from hashlib import sha256
import json
import os
import sqlite3
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from analysis.risk_report import RiskReport, Section
from data import account_ledger, account_origins, holdings
from data.asset_catalog import WATCHLIST_SYMBOL
from strategy import STRATEGY_MAP
from utils.env import atomic_write_toml
from utils.notify import Notifier


WATCHLIST = Path("watchlist.toml")
config_lock = Lock()
_preview_lock = Lock()
_previews = OrderedDict()


def require_local(request: Request):
    origin = request.headers.get("origin", "")
    try:
        source = urlsplit(origin)
        valid = (source.scheme == "http" and source.hostname in {"localhost", "127.0.0.1"}
                 and source.port in {5173, request.url.port}
                 and request.url.hostname in {"localhost", "127.0.0.1"}
                 and request.headers.get("x-traderbridge-action") == "confirm"
                 and request.headers.get("content-type", "").split(";")[0] == "application/json")
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(403, "仅允许从本机工作台确认操作")


def remember(kind, data):
    """Short-lived single-use handles prevent client-submitted reports or snapshots."""
    token = token_urlsafe(32)
    with _preview_lock:
        _previews[(kind, token)] = (monotonic() + 900, data)
        while len(_previews) > 64:
            _previews.popitem(last=False)
    return token


class Confirmation(BaseModel):
    token: str = Field(min_length=1, max_length=100)


def consume(kind, token):
    with _preview_lock:
        item = _previews.pop((kind, token), None)
    if not item or item[0] < monotonic():
        raise HTTPException(409, "内容已过期或已提交，请刷新后重试")
    return item[1]


def send_report(token):
    if os.getenv("TRADERBRIDGE_SANDBOX") == "1":
        raise HTTPException(403, "演练环境禁止发送飞书消息")
    report = consume("report", token)
    notifier = Notifier(async_mode=False)
    if not notifier.available:
        raise HTTPException(409, "飞书未配置")
    card = RiskReport.format_feishu_card({
        **report, "sections": [Section(**section) for section in report["sections"]],
    })
    if not notifier.enqueue({"msg_type": "interactive", "card": card}):
        raise HTTPException(502, "飞书发送失败，请检查通知配置和日志")


class WatchlistChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str
    operation: Literal["add", "edit", "delete"]
    original: str = ""
    symbol: str = ""
    name: str = Field(default="", max_length=100)
    active: str = ""
    monitor: list[str] = Field(default_factory=list)


def revision(config):
    encoded = json.dumps(config["watchlist"] if "watchlist" in config else [],
                         sort_keys=True, default=str).encode()
    return sha256(encoded).hexdigest()


def is_assigned(path, symbol):
    if path is None or not path.exists():
        return False
    try:
        with account_ledger.transaction(path) as db:
            return account_origins.is_assigned(db, symbol)
    except (sqlite3.Error, holdings.LedgerConflict) as exc:
        raise HTTPException(409, "分户账本不可用，请先核对账户归属") from exc


@contextmanager
def manual_write(path, accounts_db, symbol):
    # Acquire the same manual write lock as transfer() BEFORE checking ownership.
    with holdings.ledger(path, writing=True) as db:
        if is_assigned(accounts_db, symbol):
            raise HTTPException(409, "此标的已归户，请切换到券商账户操作")
        yield db


def _check_account_positions(path, symbol):
    if path is None or not path.exists():
        return
    try:
        with account_ledger.transaction(path) as db:
            for account in account_ledger.accounts(db):
                rows = account_ledger.history(db, account["id"])
                position = holdings.balances(rows).get(symbol)
                if position and position["quantity"] > 0:
                    raise HTTPException(409, "分户账本仍有持仓，不能删除或更改代码")
    except (sqlite3.Error, holdings.LedgerConflict) as exc:
        raise HTTPException(409, "无法核对分户账本，未修改观察列表") from exc


def change_watchlist(change: WatchlistChange, cache, accounts_db=None):
    import tomlkit

    with config_lock:
        original = WATCHLIST.read_bytes()
        doc = tomlkit.parse(original.decode("utf-8"))
        if revision(doc.unwrap()) != change.revision:
            raise HTTPException(409, "观察列表已变化，请刷新后重试")
        if "watchlist" not in doc:
            doc.add("watchlist", tomlkit.aot())
        rows = doc["watchlist"]
        symbols = [row["symbol"].strip().upper() for row in rows]
        index = None
        if change.operation != "add":
            key = change.original.strip().upper()
            if symbols.count(key) != 1:
                raise HTTPException(409, "原始标的不存在或重复")
            index = symbols.index(key)
            if change.operation == "delete" or change.symbol.strip().upper() != key:
                _check_account_positions(accounts_db, key)
                with holdings.ledger(cache.db_path) as db:
                    position = holdings.balances(holdings.entries(db)).get(key)
                if position and position["quantity"] > 0 and not is_assigned(accounts_db, key):
                    raise HTTPException(409, f"{key} 仍有真实持仓，清仓前不能删除或更改代码")
        if change.operation == "delete":
            del rows[index]
        else:
            symbol = change.symbol.strip().upper()
            if not WATCHLIST_SYMBOL.fullmatch(symbol):
                raise HTTPException(422, "标的代码格式无效")
            if any(s == symbol and i != index for i, s in enumerate(symbols)):
                raise HTTPException(409, "标的代码已存在")
            strategies = [change.active, *change.monitor]
            if len(set(strategies)) != len(strategies) or not set(strategies) <= STRATEGY_MAP.keys():
                raise HTTPException(422, "策略不存在或重复")
            values = dict(symbol=symbol, name=change.name.strip() or symbol,
                          active=change.active, monitor=change.monitor)
            if index is None:
                rows.append(values)
            else:
                if not isinstance(rows[index]["active"], str):
                    raise HTTPException(422, "组合策略请在配置文件中编辑")
                rows[index].update(values)
        content = tomlkit.dumps(doc)
        if tomlkit.parse(content).unwrap() != doc.unwrap() or WATCHLIST.read_bytes() != original:
            raise HTTPException(409, "配置已变化或校验失败，未写入")
        atomic_write_toml(WATCHLIST, content)
