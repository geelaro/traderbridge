"""A single claim has one epistemic category. Commentary stays separate."""
from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from api.schemas.briefings import Slot

RecordId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Note = Annotated[str, Field(max_length=2000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Citation(Strict):
    day: date
    slot: Slot
    version: int = Field(ge=1)


class Claim(Strict):
    asset_id: str = Field(min_length=1, max_length=80)
    category: Literal["fact", "consensus", "inference", "judgment"]
    statement: str = Field(min_length=1, max_length=4000)
    source: str = Field(min_length=1, max_length=500)
    event_at: AwareDatetime
    published_at: AwareDatetime
    acquired_at: AwareDatetime
    status: Literal["current", "delayed", "historical", "missing"]
    reliability: Literal["high", "medium", "low", "unverified"]
    rationale: str = Field(min_length=1, max_length=1000)
    bull: Note = ""
    bear: Note = ""
    bias: Note = ""
    assumption: Note = ""
    invalidation: Note = ""
    review_day: date | None = None
    briefing: Citation | None = None
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def validate_times(self):
        if self.published_at > self.acquired_at or self.event_at > self.acquired_at:
            raise ValueError("事件和发布时间不得晚于获取时间")
        return self


class Proposal(Strict):
    id: RecordId | None = None
    previous: int = Field(default=0, ge=0)
    item: Claim

    @model_validator(mode="after")
    def check_revision(self):
        if bool(self.id) != bool(self.previous) or (self.id and not self.item.reason):
            raise ValueError("修订需要记录编号、原版本和修订原因")
        return self


class Revision(Claim):
    id: RecordId
    version: int
    recorded_at: AwareDatetime


class EvidenceBoard(BaseModel):
    cutoff: AwareDatetime
    can_edit: bool
    assets: dict[str, str]
    rows: list[Revision]


class Preview(BaseModel):
    token: str
    item: Claim
    version: int


class Saved(BaseModel):
    id: RecordId
    version: int
    recorded_at: AwareDatetime
