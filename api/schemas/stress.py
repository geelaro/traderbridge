"""Explicit scenario assumptions for a saved household valuation."""
from typing import Annotated, Literal

from pydantic import Field

from api.schemas.exposure import Exposure, Symbol
from api.schemas.wealth import Input, Text

Percent = Annotated[str, Field(pattern=r"^[0-9]{1,3}(\.[0-9]{1,4})?$")]


class Scenario(Input):
    exposure: Exposure
    symbol: Symbol
    target: Percent
    manual: str | None = Field(None, pattern=r"^[0-9]{1,20}(\.[0-9]{1,6})?$")
    stock: Percent
    market: Percent
    rates: Percent
    tech: Percent
    liquidity: Percent
    rates_factor: Text
    tech_factor: Text


class Decision(Input):
    token: str = Field(min_length=1, max_length=100)
    decision: Literal["approved", "declined"]
    reason: str = Field(min_length=1, max_length=500)
