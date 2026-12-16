"""Explicit, dated manual valuation inputs for the local portfolio."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from data.funds import CURRENCIES

Money = Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=6)]
Text = Annotated[str, Field(min_length=1, max_length=60)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Mark(Input):
    value: Decimal = Field(gt=0, max_digits=22, decimal_places=10)
    day: date
    source: Text


class OtherAsset(Input):
    name: Text
    kind: Literal["cash", "investment", "locked", "debt"]
    amount: Money


class Goal(Input):
    target: Decimal = Field(gt=0, max_digits=20, decimal_places=6)
    deadline: date
    contribution: Money
    liquidity: Money


class Plan(Input):
    base: str
    day: date
    complete: bool
    scope: dict[str, Literal["invest", "personal"]]
    reserve: Money
    prices: dict[str, Mark] = Field(default_factory=dict)
    rates: dict[str, Mark] = Field(default_factory=dict)
    other: list[OtherAsset] = Field(default_factory=list, max_length=100)
    goals: dict[Literal["safety", "freedom", "ideal"], Goal] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_plan(self):
        if self.base not in CURRENCIES or self.day > date.today():
            raise ValueError("请检查基准币种和估值日期")
        if any(m.day > self.day for m in (*self.prices.values(), *self.rates.values())):
            raise ValueError("价格或汇率不能晚于估值日")
        if len({r.name.casefold() for r in self.other}) != len(self.other):
            raise ValueError("账外项目名称重复")
        return self


class Proposal(Input):
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    plan: Plan
