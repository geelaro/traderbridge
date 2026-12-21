"""Owner assessments. The server supplies the underlying records and actor."""
from datetime import date
from typing import Literal

from pydantic import Field, StrictBool

from api.schemas.evidence import Strict, RecordId
from api.schemas.opportunities import Note

Horizon = Literal["short", "medium", "core"]
GATES = {
    "logic": "投资逻辑", "edge": "市场预期差", "evidence": "证据",
    "reward": "风险收益", "budget": "组合预算", "exit": "执行与证伪",
}


class Assessment(Strict):
    result: Literal["pass", "fail", "missing"]
    note: Note


class Decision(Strict):
    asset_id: Note
    horizon: Horizon
    previous: int = Field(ge=0)
    opportunity_version: int = Field(ge=1)
    evidence: dict[RecordId, int] = Field(max_length=30)
    reservation: int | None = Field(default=None, ge=1)
    expires: date
    gates: dict[Literal["logic", "edge", "evidence", "reward", "budget", "exit"], Assessment] = Field(min_length=6)
    status: Literal["watch", "pending", "approved", "defer", "reject", "invalid"]
    reason: Note


class Confirm(Strict):
    token: str = Field(min_length=1, max_length=100)
    approve: StrictBool = False
