"""Public backtest interfaces. Load only the requested engine components."""
from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .trader import BacktestEngine, BacktestResult, Trade
    from .execution import (
        ExecutionConfig, ExecutionModel, ExecutionPlan, ExecutionResult, ExecutionStyle, ExecutionTiming,
    )
    from .portfolio import PortfolioBacktest, PortfolioResult, Leg, DEFAULT_PORTFOLIO
    from .portfolio_accounting import PortfolioTrade
    from .optimize import grid_search, walk_forward, PARAM_GRIDS


_EXPORTS = {
    "trader": ("BacktestEngine", "BacktestResult", "Trade"),
    "execution": ("ExecutionConfig", "ExecutionModel", "ExecutionPlan", "ExecutionResult",
                  "ExecutionStyle", "ExecutionTiming"),
    "portfolio": ("PortfolioBacktest", "PortfolioResult", "Leg", "DEFAULT_PORTFOLIO"),
    "portfolio_accounting": ("PortfolioTrade",),
    "optimize": ("grid_search", "walk_forward", "PARAM_GRIDS"),
}
_MODULES = {name: module for module, names in _EXPORTS.items() for name in names}
__all__ = list(_MODULES)


def __getattr__(name):
    if name in _MODULES:
        value = getattr(import_module(f".{_MODULES[name]}", __name__), name)
    elif name in _EXPORTS:
        value = import_module(f".{name}", __name__)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()).union(__all__, _EXPORTS))
