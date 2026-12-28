import os
import sqlite3
from functools import lru_cache
from threading import Lock

from fastapi import Depends, HTTPException, Request, Response

from api.services.local_actions import require_local
from api.services.today_store import TodayStore
from data import DataProvider
from data.cache import CacheManager
from data.holdings import LedgerConflict
from utils.env import load_toml


local_write = [Depends(require_local)]
_provider_lock = Lock()


def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


def owner_book(request: Request, response: Response):
    if getattr(request.state, "dashboard_role", None) != "owner":
        raise HTTPException(403, "分户账本仅限已登录的所有者")
    private_response(response)
    try:
        yield request.app.state.accounts_db
    except LedgerConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(409, "分户账本不可用，请检查文件和权限") from exc


@lru_cache(maxsize=1)
def _provider() -> DataProvider:
    provider = DataProvider()
    if os.getenv("TRADERBRIDGE_SANDBOX") != "1":
        provider.today_store = TodayStore(provider.cache.db_path)
    return provider


def get_provider() -> DataProvider:
    # Concurrent cold misses on lru_cache alone can instantiate four providers.
    with _provider_lock:
        return _provider()


get_provider.cache_info = _provider.cache_info
get_provider.cache_clear = _provider.cache_clear


@lru_cache(maxsize=1)
def get_cache() -> CacheManager:
    return CacheManager()


def get_config() -> dict:
    return load_toml("watchlist.toml")
