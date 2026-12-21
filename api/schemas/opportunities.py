"""A single price observation and horizon shared by all three cases."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=6)]
Note = Annotated[str, Field(min_length=1, max_length=600)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Case(Input):
    target: Money
    probability_pct: Decimal = Field(ge=0, le=100, decimal_places=4)
    assumption: Note
    basis: Note


class Estimate(Input):
    current: Money = Field(gt=0)
    source: Note
    dividend: Money | None = None
    fees: Money | None = None
    bear: Case
    base: Case
    bull: Case

    @model_validator(mode="after")
    def coherent(self):
        if self.bear.probability_pct + self.base.probability_pct + self.bull.probability_pct != 100:
            raise ValueError("三种情景的概率合计必须为 100%")
        if not self.bear.target <= self.base.target <= self.bull.target:
            raise ValueError("目标价应按悲观、基准、乐观从低到高排列")
        return self


class Opportunity(Input):
    asset_id: Note
    horizon: Literal["short", "medium", "core"]
    previous: int = Field(ge=0)
    as_of: date
    due: date
    thesis: Note
    uncertainty: Note
    estimate: Estimate | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.due <= self.as_of:
            raise ValueError("目标日须晚于观察日")
        return self
