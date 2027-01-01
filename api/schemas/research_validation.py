"""Public projection of a frozen R18 run. No observations from live accounts."""
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

Side = Literal["U", "L"]
Micros = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,26})$")]


class ObservationRow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    day: str = Field(max_length=10)
    signal_at: str = Field(max_length=40)
    observed: str = Field(max_length=40)
    source: str = Field(min_length=1, max_length=200)
    nav: Micros
    trade: Micros
    cost: Micros | None
    new_debt: Micros
    gross_bp: int = Field(ge=0, le=2147483647)
    p: FiniteFloat
    b0: FiniteFloat
    b2: FiniteFloat
    rf: FiniteFloat
    turnover: FiniteFloat
    signal: bool


class ObservationPreview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str = Field(max_length=64)
    revision: str = Field(max_length=32)
    head: str = Field(max_length=64)
    side: Side
    row: ObservationRow
    risk: bool
    falsified: bool


class ObservationConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    token: str = Field(min_length=1, max_length=100)
    verified: bool


class Metric(BaseModel):
    first: date
    last: date
    n: int
    cumulative: FiniteFloat
    cagr: FiniteFloat
    mdd: FiniteFloat
    sharpe: FiniteFloat | None
    vol: FiniteFloat
    annual_turnover: FiniteFloat
    trades: int
    completed: int
    dSharpe_B0: FiniteFloat | None = None
    dSharpe_B2: FiniteFloat | None = None
    net_cost: str
    finance: str
    interest: str


class Point(BaseModel):
    day: date
    nav: str
    exposure: FiniteFloat


class Check(BaseModel):
    value: bool | FiniteFloat | None
    threshold: bool | FiniteFloat
    op: Literal[">", ">="]
    passed: bool


class Window(BaseModel):
    n: int
    sharpe0: FiniteFloat | None
    sharpe2: FiniteFloat | None
    mdd: FiniteFloat
    excess: FiniteFloat
    trades: int


class Monitor(BaseModel):
    state: Literal["NOT_ENOUGH_OBSERVATIONS", "PROSPECTIVE_OBSERVING", "REVIEW_REQUIRED", "INVALIDATED"]
    side: Side | None
    level: Literal["L0", "L3", "NOT_RUN"]
    coverage: int | None = None
    first_review: date | None = None
    first_invalid: date | None = None
    cost_review: bool | None = None
    windows: dict[Literal["63", "126", "252"], Window] = {}


class Results(BaseModel):
    evidence: Literal["DATA_INSUFFICIENT"]
    checks: dict[str, Check]
    blockers: list[str]
    paths: dict[str, list[Point]]
    metrics: dict[str, dict[str, Metric]]
    monitor: Monitor | None


class MissingFeed(BaseModel):
    status: Literal["PENDING", "MISSING", "EARLY", "LATE"]
    last_status: Literal["OBSERVED", "NETWORK_ERROR", "HTTP_ERROR", "INVALID", "STALE", "REDIRECT"] | None
    last_attempt: datetime | None


class ReceiptGap(BaseModel):
    day: date
    deadline: datetime
    missing: dict[Literal["VIX", "SPY"], MissingFeed]


class Watch(BaseModel):
    checked_at: datetime
    collecting: bool
    monitor: str
    session: date | None
    expected: int
    complete: int
    pairs: int
    gaps: list[date]
    gap_details: list[ReceiptGap] = Field(default_factory=list, max_length=10)
    feeds: dict[str, str]


class ValidationReport(BaseModel):
    run_id: str
    protocol: str
    snapshot: str
    level: Literal["L0", "L1"]
    core: str
    side: Side
    state: Literal["PASS", "BLOCKED", "FAIL", "INTERRUPTED", "RUNNING"]
    results: Results | None
    watch: Watch | None = None
    watch_error: bool = False
