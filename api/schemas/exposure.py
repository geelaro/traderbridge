"""User-supplied dated, single-level disclosures, independent of the live watchlist."""
from datetime import date
from typing import Annotated

from pydantic import Field, model_validator

from api.schemas.wealth import Input, Text

Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9.^=_-]{0,31}$")]


class Classification(Input):
    industry: Text | None = None
    region: Text | None = None
    currency: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    ai: Text | None = None
    factors: list[Text] = Field(default_factory=list, max_length=12)


class Component(Input):
    symbol: Symbol
    weight_pct: str | None = Field(default=None, pattern=r"^[0-9]{1,3}(\.[0-9]{1,4})?$")


class Edition(Input):
    disclosed: date
    available: date
    revision: int = Field(strict=True, ge=1, le=2**31-1)
    components: list[Component] = Field(max_length=10000)

    @model_validator(mode="after")
    def dates(self):
        if self.available < self.disclosed:
            raise ValueError("可获知日不能早于披露日")
        return self


class Fund(Input):
    name: Text
    exchange: Text
    identifier: Text
    source: Text
    valid_from: date
    valid_until: date | None = None
    editions: list[Edition] = Field(max_length=100)


class Exposure(Input):
    version: int = Field(strict=True, ge=1, le=2**53-1)
    funds: dict[Symbol, Fund] = Field(max_length=200)
    stocks: dict[Symbol, Classification] = Field(max_length=20000)


class RiskExposure(Exposure):
    budget_version: int = Field(strict=True, ge=0, le=2**53-1)
    drop_pct: str = Field(pattern=r"^[0-9]{1,3}(\.[0-9]{1,4})?$")
