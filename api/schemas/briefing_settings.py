from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool

Clock = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
Source = Annotated[str, Field(pattern=r"^https://chatgpt\.com/(?:c|share)/[\w-]+$", max_length=512)]


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["test", "save", "sync", "clear", "disable"]
    revision: str = Field(max_length=64)
    repository: str = Field(default="", max_length=150)
    repository_id: int = Field(default=0, ge=0, le=2**53-1)
    token: SecretStr = SecretStr("")
    allowed_sources: list[Source] = Field(default_factory=list, max_length=100)
    pull_times: list[Clock] = Field(default_factory=lambda: ["09:00", "15:00"], min_length=2, max_length=2)
    automatic: StrictBool = False
    allow_archive: StrictBool = False
    allow_import: StrictBool = False
