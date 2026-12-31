"""Decimal string adapters for the six-place pios_core contracts.

Valuation marks round to nearest. Approved spending and loss ceilings must
never round up. Full-precision quantities and prices use separate contracts.
"""
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP, localcontext
from typing import Annotated

from fastapi import HTTPException
from pydantic import Field

Amount = Annotated[str, Field(pattern=r"^[0-9]{1,20}\.[0-9]{6}$")]
_UNIT = Decimal("0.000001")


def exact_amount(value) -> str:
    """Keep full precision for look-through exposures and stress inputs."""
    raw = format(Decimal(value), "f")
    return raw.rstrip("0").rstrip(".") if "." in raw else raw


def fixed(value) -> str:
    with localcontext() as ctx:
        ctx.prec = 72
        return format(Decimal(value).quantize(_UNIT, rounding=ROUND_HALF_UP), "f")


def negated(value) -> str:
    return fixed(Decimal(value).copy_negate())


def budget_amount(value) -> str:
    try:
        number = Decimal(value)
        if not number.is_finite() or not 0 < number < 10**20:
            raise InvalidOperation
        with localcontext() as ctx:
            ctx.prec = 72
            return format(number.quantize(_UNIT, rounding=ROUND_DOWN), "f")
    except (InvalidOperation, TypeError, ValueError):
        raise HTTPException(409, "预算金额无效，请核对账本") from None
