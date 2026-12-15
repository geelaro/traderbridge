from functools import lru_cache

from data import DataProvider
from data.cache import CacheManager
from utils.env import load_toml


@lru_cache(maxsize=1)
def get_provider() -> DataProvider:
    return DataProvider()


@lru_cache(maxsize=1)
def get_cache() -> CacheManager:
    return CacheManager()


def get_config() -> dict:
    return load_toml("watchlist.toml")
