"""Human assessments of the two scheduled briefing slots."""
from typing import Annotated, Literal

from pydantic import Field, model_validator

from analysis.briefing_delta import CHECKS, FIELDS
from api.schemas.evidence import Citation, Strict

Note = Annotated[str, Field(max_length=2000)]


class Check(Strict):
    status: Literal["covered", "uncovered", "failed"]
    note: Note

    @model_validator(mode="after")
    def explain(self):
        if self.status != "uncovered" and not self.note:
            raise ValueError("已核对项须填写依据，获取失败须注明原因")
        return self


class Assessment(Strict):
    checks: dict[str, Check]
    outcome: Literal["morning", "missing_baseline", "unchanged", "changed", "uncovered", "failed"]
    reason: Note
    changes: dict[str, Note]

    @model_validator(mode="after")
    def validate_coverage(self):
        if set(self.checks) != set(CHECKS):
            raise ValueError("请逐项核对 SPCX 的七项内容")
        if not self.reason:
            raise ValueError("请填写本次核对依据或缺失原因")
        if self.outcome == "changed":
            if set(self.changes) != set(FIELDS) or not any(self.changes.values()):
                raise ValueError("请记录至少一项实质变化")
        elif self.changes:
            raise ValueError("仅确认有实质变化时可填写增量")
        return self


class Proposal(Strict):
    edition: Citation
    previous: int = Field(ge=0)
    morning_revision: int = Field(ge=0)
    assessment: Assessment
