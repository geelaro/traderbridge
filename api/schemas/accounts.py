"""Local account registration and import requests. No broker credentials."""

import csv
import io
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.schemas.holdings import Entry


class Split(Entry):
    kind: Literal["split"]
    price: Decimal = Field(ge=0, le=0)


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    broker: Literal["IBKR", "LONGPORT", "FUTU", "SCHWAB", "OTHER"]
    alias: str = Field(pattern=r"^[a-zA-Z\u4e00-\u9fff][a-zA-Z0-9_\-\u4e00-\u9fff]{0,31}$")
    broker_name: str | None = Field(
        default=None, max_length=40,
        pattern=r"^[a-zA-Z0-9一-鿿][a-zA-Z0-9一-鿿 .&()（）·_-]*$",
    )

    @model_validator(mode="after")
    def check_custom_name(self):
        name = self.broker_name
        if name is not None and (self.broker != "OTHER" or not any(c.isalpha() for c in name)
                                 or name.upper() in {"IBKR", "LONGPORT", "FUTU", "SCHWAB", "OTHER"}):
            raise ValueError("自定义名称仅用于其他券商，请使用券商名称或选择预设券商")
        return self


class ImportFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=128000)


class ManualRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    symbol: str = Field(min_length=1, max_length=32)
    day: str = Field(max_length=10)
    kind: Literal["opening", "buy", "sell", "split"]
    quantity: str = Field(max_length=32)
    price: str = Field(max_length=32)
    fee: str = Field(default="0", max_length=32)

    def as_csv(self, header):
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=header)
        writer.writeheader()
        writer.writerow(self.model_dump())
        return stream.getvalue()


class UndoBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(ge=0)


class FundEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    external_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    day: date
    kind: Literal["opening", "deposit", "withdrawal", "borrow", "repay", "dividend",
                  "fee", "transfer", "fx", "check"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    amount: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    debt: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    peer: str | None = None
    target_currency: str | None = None
    received: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)


class UndoFund(BaseModel):
    id: int = Field(gt=0)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: str = Field(pattern=r"^[a-f0-9]{32}$")
    symbol: str = Field(min_length=1, max_length=32)
    token: str | None = Field(default=None, min_length=1, max_length=128)
