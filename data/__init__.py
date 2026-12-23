"""Public data interfaces, loaded only when requested."""
from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .cache import CacheManager, OhlcvCache, StateStore, OpsLogger
    from .provider import DataProvider
    from .protocol import DataSource, classify_symbol, CN_SYMBOLS

_EXPORTS = {
    "DataProvider": "provider",
    "DataSource": "protocol",
    "classify_symbol": "protocol",
    "CN_SYMBOLS": "protocol",
    "CacheManager": "cache",
    "OhlcvCache": "cache",
    "StateStore": "cache",
    "OpsLogger": "cache",
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    if name in _EXPORTS:
        module = import_module(f".{_EXPORTS[name]}", __name__)
        value = getattr(module, name)
    elif name in _EXPORTS.values():
        value = import_module(f".{name}", __name__)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()).union(__all__, _EXPORTS.values()))
