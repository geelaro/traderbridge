from importlib import import_module
from typing import TYPE_CHECKING

from .bootstrap import setup_runtime
from .env import load_toml
from .logging import get_logger, setup_logging

if TYPE_CHECKING:
    from .notify import Notifier, NotifyLogHandler, install_notify_log_handler

__all__ = [
    "setup_runtime",
    "get_logger", "setup_logging", "Notifier", "load_toml",
    "NotifyLogHandler", "install_notify_log_handler",
]


def __getattr__(name):
    if name in {"Notifier", "NotifyLogHandler", "install_notify_log_handler"}:
        notify = import_module(".notify", __name__)

        value = getattr(notify, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()).union(__all__))
