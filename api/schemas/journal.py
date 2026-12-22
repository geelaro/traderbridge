from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from api.schemas.evidence import Strict
from api.schemas.opportunities import Note

Key = Annotated[int, Field(strict=True, ge=1, le=2**53-1)]


class Diary(Strict):
    kind: Literal["diary"]
    day: date
    previous: int = Field(strict=True, ge=0)
    text: Note
    minutes: int = Field(strict=True, ge=0, le=1440)
    review_id: Key | None = None


class Rule(Strict):
    kind: Literal["rule"]
    previous: int = Field(strict=True, ge=0)
    subject: str = Field(min_length=1, max_length=64)
    reason: Note
    review_id: Key | None = None
    restore: Key | None = None

    @model_validator(mode="after")
    def source(self):
        if (self.review_id is None) == (self.restore is None):
            raise ValueError("请选择一项原始提案或历史版本")
        return self


class Confirmation(Strict):
    token: str = Field(min_length=1, max_length=100)
    approve: StrictBool = False
