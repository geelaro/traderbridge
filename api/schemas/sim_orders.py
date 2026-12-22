"""Only manual simulation events. The plan supplies quantity and account at opening."""
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, field_validator

from api.schemas.evidence import RecordId, Strict

PlanId = Annotated[int, Field(strict=True, ge=1, le=2**53-1)]
Cash = Annotated[str, Field(pattern=r"^[0-9]{1,20}(\.[0-9]{1,6})?$")]


class Receipt(Strict):
    ref: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:/-]+$")


class Order(Receipt):
    kind: Literal["open", "cancel"]
    plan_id: PlanId


class Trade(Receipt):
    quantity: int = Field(strict=True, ge=1, le=2**53-1)
    price: Cash
    fee: Cash
    executed_at: AwareDatetime

    @field_validator("price", "fee")
    @classmethod
    def fixed(cls, value, info):
        if info.field_name == "price" and not Decimal(value):
            raise ValueError("成交价须大于零")
        return format(Decimal(value), ".6f")


class Fill(Trade):
    kind: Literal["fill"]
    plan_id: PlanId


class Reduction(Trade):
    kind: Literal["reduce"]
    plan_id: PlanId
    reason: Literal["price_stop", "invalidation", "rebalance"]


class Unmatched(Trade):
    kind: Literal["unmatched"]
    account_id: RecordId
    symbol: str = Field(min_length=1, max_length=32)
