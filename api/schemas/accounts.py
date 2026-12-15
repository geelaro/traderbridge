"""Local account registration and import requests. No broker credentials."""

import csv
import io
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    broker: Literal["IBKR", "LONGPORT", "FUTU", "SCHWAB", "OTHER"]
    alias: str = Field(pattern=r"^[a-zA-Z\u4e00-\u9fff][a-zA-Z0-9_\-\u4e00-\u9fff]{0,31}$")


class ImportFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=128000)


class ManualRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    symbol: str = Field(min_length=1, max_length=32)
    day: str = Field(max_length=10)
    kind: Literal["opening", "buy", "sell"]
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
