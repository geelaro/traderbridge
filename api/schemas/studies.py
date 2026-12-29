"""Manual strategy specifications and revisions of a market observation."""
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from api.schemas.wealth import Input

Text = Annotated[str, Field(min_length=1, max_length=800)]
Key = Annotated[str, Field(min_length=1, max_length=100)]
Id = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class Strategy(Input):
    kind: Literal["strategy"]
    name: Key
    family: Literal["trend", "relative", "surprise"]
    universe: list[Key] = Field(min_length=1, max_length=64)
    benchmark: Literal["SPY", "QQQ", "VGT", "SMH"]
    hypothesis: Text
    mechanism: Text
    horizon: Key
    allocation_horizon: Literal["short", "medium", "core"] | None = None
    entry: Text
    exit: Text
    sample: Text
    costs: Text
    regime: Text
    invalidation: Text


class Event(Input):
    kind: Literal["event"]
    strategy: Id
    strategy_version: int = Field(ge=1)
    symbol: Key
    event_key: Key
    category: Key
    source: Text
    evidence: Text
    published_at: AwareDatetime
    acquired_at: AwareDatetime
    consensus: Text
    initial: Text
    revision: Text | None = None
    outcome: Literal["pending", "success", "failure", "untraded", "abandoned"]


class Proposal(Input):
    item: Strategy | Event = Field(discriminator="kind")
    previous: int = Field(default=0, ge=0)
    id: Id | None = None
    reason: Text | None = None

    @model_validator(mode="after")
    def version(self):
        if bool(self.previous) != bool(self.id) or bool(self.previous) != bool(self.reason):
            raise ValueError("修订需指定原记录、版本与原因")
        return self
