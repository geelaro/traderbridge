import os
from functools import lru_cache
from threading import Lock

from data import DataProvider
from data.cache import CacheManager
from utils.env import load_toml
from api.services.today_store import TodayStore


_provider_lock = Lock()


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
