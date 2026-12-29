"""Experimental weights; no executable order fields."""
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StrictBool

from api.schemas.decisions import SizeRequest
from api.schemas.evidence import RecordId, Strict

Text = Annotated[str, Field(min_length=1, max_length=600)]

Dimension = Literal["fundamental", "valuation", "trend", "macro"]
Amount = Annotated[str, Field(pattern=r"^[0-9]{1,20}(\.[0-9]{1,6})?$")]


class Rating(Strict):
    id: RecordId
    version: int = Field(strict=True, ge=1)
    score: str = Field(pattern=r"^(0(\.[0-9]{1,6})?|1(\.0{1,6})?)$")
    basis: Text


class Review(SizeRequest):
    account_id: RecordId
    strategy: RecordId
    strategy_version: int = Field(strict=True, ge=1)
    ratings: dict[Dimension, Rating] = Field(min_length=4, max_length=4)
    max_age_days: int = Field(strict=True, ge=1, le=3650)
    observed_at: AwareDatetime
    source: Text
    maximum: Amount
    buffer: Amount
    cost: Amount
    slippage: Amount
    frozen: Amount
    risk_pct: Amount
    invalidated: StrictBool
    cycle: Text
    invalidation: Text
