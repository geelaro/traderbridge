"""ChatGPT export v1. No inferred times or synthetic source identifiers."""
from datetime import date, datetime
from hashlib import sha256
from typing import Annotated, Literal
import re

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from data.briefing_content import content_digest
from api.schemas.briefings import BriefingImport, SGT, Slot

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Version = Annotated[int, Field(strict=True, ge=1, le=999999)]


class Export(BriefingImport):
    schema_version: Literal["1"]
    source_id: Identifier
    message_id: Identifier
    source_version: Version
    published_at: AwareDatetime
    complete: StrictBool
    original_bytes: int = Field(strict=True, gt=0)
    content_sha256: Digest
    baseline_source_id: Identifier | None = None
    baseline_source_version: Version | None = None
    baseline_sha256: Digest | None = None

    @model_validator(mode="after")
    def verify_export(self):
        if not re.fullmatch(r"https://chatgpt\.com/(?:c|share)/[\w-]+", self.source):
            raise ValueError("invalid_source")
        if not self.event_at <= self.published_at <= self.acquired_at:
            raise ValueError("invalid_times")
        if not self.complete or len(self.content.encode()) != self.original_bytes:
            raise ValueError("incomplete")
        if not re.search(r"https?://[^\s)]+", self.content):
            raise ValueError("missing_links")
        if content_digest(self.content) != self.content_sha256:
            raise ValueError("digest_mismatch")
        if self.slot == "14:00":
            if not self.baseline_source_id or not self.baseline_source_version:
                raise ValueError("missing_reference")
        elif self.baseline_source_id or self.baseline_source_version or self.baseline_sha256:
            raise ValueError("unexpected_reference")
        return self


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: Identifier
    source_version: Version
    content_sha256: Digest


class Capture(BaseModel):
    """Unverified original. Never valid as a research import."""
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["archive-1"]
    status: Literal["archived_unverified"]
    day: date
    slot: Slot
    source: str = Field(pattern=r"^https://chatgpt\.com/(c|share)/[a-zA-Z0-9_-]+$", max_length=300)
    message_id: Identifier
    message_url: str | None = Field(default=None, max_length=512)
    source_id: Identifier | None
    capture_version: Version
    source_version: Version | None
    published_at: AwareDatetime
    acquired_at: AwareDatetime
    event_at: AwareDatetime | None
    fact_sources: dict[str, str] | None
    baseline: Reference | None
    missing: dict[str, str]
    content: str = Field(min_length=1, max_length=200000)
    complete: StrictBool
    original_bytes: int = Field(strict=True, gt=0)
    raw_sha256: Digest
    content_sha256: Digest

    @field_validator("published_at", "acquired_at", "event_at", "day", mode="before")
    @classmethod
    def explicit_times(cls, value):
        if value is not None and (not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}", value)):
            raise ValueError("invalid_times")
        return value

    @model_validator(mode="after")
    def verify_capture(self):
        if self.message_url is not None and not re.fullmatch(
                re.escape(self.source) + r"[?#][a-zA-Z0-9_./=&:%-]+", self.message_url):
            raise ValueError("invalid_message_url")
        raw = self.content.encode()
        if not self.complete or not self.content.removeprefix("\ufeff").strip() or "\0" in self.content:
            raise ValueError("incomplete")
        if self.original_bytes != len(raw) or self.raw_sha256 != sha256(raw).hexdigest():
            raise ValueError("raw_mismatch")
        if self.content_sha256 != content_digest(self.content):
            raise ValueError("digest_mismatch")
        if (self.published_at.astimezone(SGT).date() != self.day
                or not self.published_at <= self.acquired_at <= datetime.now(SGT)
                or self.event_at and self.event_at > self.published_at):
            raise ValueError("invalid_times")
        fields = {"event_at", "source_id", "source_version", "fact_sources"}
        if self.slot == "14:00":
            fields.add("baseline")
        elif self.baseline:
            raise ValueError("unexpected_reference")
        if self.fact_sources is not None and (not self.fact_sources or any(
                not key.strip() or not re.fullmatch(r"https?://\S+", url)
                for key, url in self.fact_sources.items())):
            raise ValueError("invalid_sources")
        if (set(self.missing) != {k for k in fields if getattr(self, k) is None}
                or any(not reason.strip() or len(reason) > 300 for reason in self.missing.values())):
            raise ValueError("missing_reasons")
        return self
