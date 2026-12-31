"""ChatGPT export v1. No inferred times or synthetic source identifiers."""
from typing import Annotated, Literal
import re

from pydantic import AwareDatetime, Field, StrictBool, model_validator

from analysis.briefing_delta import content_digest
from api.schemas.briefings import BriefingImport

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
