"""Explicit percentage limits and manually estimated stress losses."""
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from api.schemas.wealth import Input, Mark, Text

Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=4)]
Positive = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=6)]


class Exposure(Input):
    bucket: Literal["core", "active"]
    industry: Text
    factors: list[Text] = Field(min_length=1, max_length=20)


class Position(Exposure):
    stress: Percent = Field(gt=0)


class Reservation(Exposure):
    symbol: Text
    quote: Mark | None = None
    amount: Positive
    loss: Positive

    @model_validator(mode="after")
    def valid_loss(self):
        if self.loss > self.amount:
            raise ValueError("预计风险不能大于计划投入")
        return self


class Targets(Input):
    core: Percent
    active: Percent
    reserve: Percent

    @model_validator(mode="after")
    def balanced(self):
        if self.core + self.active + self.reserve != 100:
            raise ValueError("三类资金目标之和必须为 100%")
        return self


class Limits(Input):
    single: Percent
    portfolio: Percent
    symbol: Percent
    industry: Percent
    factor: Percent
    liquidity: Percent


class Rules(Input):
    volatility_cap: Percent | None = Field(default=None, gt=0)
    targets: Targets
    limits: Limits
    positions: dict[str, Position]
    basis: str = Field(min_length=1, max_length=300)


class Change(Input):
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    rules: Rules
    checked: bool
    proposal: Reservation | None = None
    release: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def one_action(self):
        if self.proposal and self.release:
            raise ValueError("请分别核对新增和释放")
        return self
