import os
import sqlite3
from contextlib import ExitStack, asynccontextmanager
from functools import lru_cache
from threading import Lock

from fastapi import Depends, HTTPException, Request, Response

from api.services.local_actions import require_local
from api.services.today_load import discard_history
from api.services.today_store import TodayStore
from data import DataProvider
from data.cache import CacheManager
from data.holdings import LedgerConflict
from utils.env import load_toml


local_write = [Depends(require_local)]
_resource_lock = Lock()
_resource_users = 0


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
    with _resource_lock:
        return _provider()


get_provider.cache_info = _provider.cache_info
get_provider.cache_clear = _provider.cache_clear


@lru_cache(maxsize=1)
def _cache() -> CacheManager:
    return CacheManager()


def get_cache() -> CacheManager:
    with _resource_lock:
        return _cache()


get_cache.cache_info = _cache.cache_info
get_cache.cache_clear = _cache.cache_clear


@asynccontextmanager
async def dashboard_resources():
    """Only the last overlapping app lifespan owns process-wide cleanup."""
    global _resource_users
    with _resource_lock:
        _resource_users += 1
    try:
        yield
    finally:
        with _resource_lock:
            _resource_users -= 1
            if not _resource_users:
                with ExitStack() as cleanup:
                    if _cache.cache_info().currsize:
                        cleanup.callback(_cache().close)
                        _cache.cache_clear()
                    if _provider.cache_info().currsize:
                        provider = _provider()
                        _provider.cache_clear()
                        cleanup.callback(provider.cache.close)
                        discard_history(provider)


def get_config() -> dict:
    return load_toml("watchlist.toml")
