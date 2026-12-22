"""Owner-authored review. Source data and proposal status are server-owned."""
from typing import Literal

from pydantic import Field

from api.schemas.decisions import Horizon
from api.schemas.evidence import Strict
from api.schemas.opportunities import Note


class Review(Strict):
    asset_id: Note
    horizon: Horizon
    opportunity_version: int = Field(strict=True, ge=1)
    previous: int = Field(strict=True, ge=0)
    judgment: Literal["good", "poor"]
    reasoning: Note
    discipline: Note
    outcome: Literal["pending", "good", "poor"]
    evidence: Note
    cause: Literal["research", "decision", "execution", "external", "unclear"]
    lesson: Note
    proposal: Note | None = None
    realized_scenario: Literal["bear", "base", "bull"] | None = None
