from typing import TYPE_CHECKING

from .base import (
    Account,
    Broker,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
)

if TYPE_CHECKING:
    from .futu import FutuBroker
    from .mock import MockBroker


def __getattr__(name):
    if name == "MockBroker":
        from .mock import MockBroker

        globals()[name] = MockBroker
        return MockBroker
    if name == "FutuBroker":
        from .futu import FutuBroker

        globals()[name] = FutuBroker
        return FutuBroker
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "Broker",
    "MockBroker",
    "FutuBroker",
    "Order",
    "OrderSide",
    "OrderStatus",
    "OrderType",
    "Position",
    "Account",
]


def __dir__():
    return sorted(set(globals()).union(__all__))
