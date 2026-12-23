from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=32)
    revision: int = Field(ge=0)


class Entry(Change):
    kind: Literal["opening", "buy", "sell"]
    day: date
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=6)
    price: Decimal = Field(gt=0, max_digits=15, decimal_places=6)
    fee: Decimal = Field(default=Decimal(0), ge=0, max_digits=15, decimal_places=6)


class Correction(Entry):
    entry_id: int = Field(gt=0, strict=True)
    fee: Decimal = Field(ge=0, max_digits=15, decimal_places=6)


class Undo(Change):
    kind: Literal["undo"]
    entry_id: int = Field(gt=0)


class Instrument(BaseModel):
    symbol: str
    name: str
    currency: str
    asset_id: str | None
    market: str
    roles: list[str]
    status: str
    listed: bool
    eligible: bool


class DirectoryItem(Instrument):
    exchange: str | None
    canonical: str | None
    aliases: list[str]
    valid_from: date | None
    valid_until: date | None


class Balance(Instrument):
    quantity: float
    basis: float
    realized: float
    last_day: str
    last_id: int


class PreviousEntry(BaseModel):
    changed_at: str
    day: str
    kind: str
    quantity: str
    price: str
    fee: str


class History(BaseModel):
    id: int
    symbol: str
    day: str
    kind: str
    quantity: float
    price: float
    fee: float
    cancelled: bool
    editable: bool = False
    edits: list[PreviousEntry] = Field(default_factory=list)
    realized: float | None = None


class Holdings(BaseModel):
    sandbox_imports: bool = False
    account_books: bool = False
    account_setup: bool = False
    revision: int
    choices: list[Instrument]
    balances: list[Balance]
    history: list[History]


class Quote(BaseModel):
    day: date
    close: float = Field(gt=0)


class HoldingMark(BaseModel):
    fees: str
    adjusted: str | None
    cumulative: str | None


class Valuation(BaseModel):
    fees: dict[str, str]
    revision: int
    quotes: dict[str, Quote]
    marks: dict[str, HoldingMark]
    totals: dict[str, str | None]
    issues: list[str]


class ReviewFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=3000)
    thesis: str = ""
    growth: str = ""
    advantage: str = ""
    valuation: str = ""
    indicators: str = ""
    invalidation: str = ""
    sizing: str = ""
    reason: str = Field(min_length=1)
    outcome: str = ""


class Review(Change):
    cycle_id: int | None = Field(default=None, gt=0, strict=True)
    day: date
    previous_id: int = Field(ge=0)
    fields: ReviewFields


class SavedReview(BaseModel):
    id: int
    day: date
    created_at: str
    fields: ReviewFields
    quantity: float
    basis: float
    realized: float


class ReviewCard(Balance):
    reviews: list[SavedReview]


class ReviewBook(BaseModel):
    revision: int
    target_date: date
    items: list[ReviewCard]
    history: list[History]


class IntradayPair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    buy_id: int = Field(gt=0, strict=True, le=2**63-1)
    sell_id: int = Field(gt=0, strict=True, le=2**63-1)
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=6)


class IntradayChange(Change):
    day: date
    version: int = Field(ge=0, strict=True)
    pairs: list[IntradayPair] | None
    save: bool = Field(default=False, strict=True)


class HoldingCycle(BaseModel):
    cycle_id: int
    symbol: str
    currency: str
    entry_ids: list[int]
    opened: date
    last: date
    closed: bool
    closed_on: date | None
    quantity: str
    basis: str
    average: str | None
    adjusted: str | None
    breakeven: str | None
    fees: str
    realized: str
    sales: list[tuple[int, str]]
    quote: Quote | None
    value: str | None
    floating: str | None
    cumulative: str | None


class CycleReport(BaseModel):
    day: date
    revision: int
    cycles: list[HoldingCycle]


class CurrentTotals(BaseModel):
    basis: str
    fees: str
    realized: str
    value: str | None
    floating: str | None
    cumulative: str | None


class CurrentReport(CycleReport):
    totals: dict[str, CurrentTotals]
