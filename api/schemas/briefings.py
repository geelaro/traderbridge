"""Manual import of an existing report. Preserve the original text verbatim."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

SGT = timezone(timedelta(hours=8), name="Asia/Singapore")
Slot = Literal["08:00", "14:00"]


class BriefingImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date
    slot: Slot
    source: str = Field(min_length=1, max_length=300)
    event_at: AwareDatetime
    acquired_at: AwareDatetime
    content: str = Field(min_length=1, max_length=200000)

    @model_validator(mode="after")
    def validate_input(self):
        self.source = self.source.strip()
        if not self.source or not self.content.lstrip("\ufeff").strip() or "\x00" in self.content:
            raise ValueError("请填写来源和有效的简报原文")
        if self.event_at > self.acquired_at or self.acquired_at > datetime.now(SGT):
            raise ValueError("事件时间不得晚于获取时间，获取时间不得晚于当前时间")
        if self.day > self.acquired_at.astimezone(SGT).date():
            raise ValueError("归档日期不得晚于新加坡获取日期")
        return self


class EditionInfo(BaseModel):
    day: date
    slot: Slot
    version: int
    source: str
    event_at: datetime
    acquired_at: datetime
    imported_at: datetime
    digest: str
    baseline: int | None


class Edition(EditionInfo):
    content: str


class History(BaseModel):
    day: date
    can_import: bool
    rows: list[EditionInfo]


class ImportResult(BaseModel):
    version: int
    duplicate: bool
    baseline: int | None


class Preview(ImportResult):
    token: str | None
    item: BriefingImport
    digest: str
