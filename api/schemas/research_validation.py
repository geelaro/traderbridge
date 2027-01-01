"""Public projection of a frozen R18 run. No observations from live accounts."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, FiniteFloat

Side = Literal["U", "L"]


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


class Watch(BaseModel):
    checked_at: datetime
    collecting: bool
    monitor: str
    session: date | None
    expected: int
    complete: int
    pairs: int
    gaps: list[date]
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
