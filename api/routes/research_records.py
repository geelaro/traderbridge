"""Private research briefings, evidence and opportunity records."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime

from api.dependencies import get_cache, local_write, private_response
from api.schemas import briefing_reviews as review_schema, briefings as briefs, evidence as evidence_schema
from api.schemas.opportunities import Opportunity
from api.schemas.studies import Proposal as StudyProposal
from api.services import briefing_reviews, briefings, company, evidence, local_actions, opportunities, studies

router = APIRouter(prefix="/research", dependencies=[Depends(private_response)])


@router.get("/briefings", response_model=briefs.History)
def briefing_history(request: Request, day: date, cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    return briefings.history(cache.db_path, day, writable)


@router.get("/briefings/archive")
def briefing_archive(day: date, cache=Depends(get_cache)):
    return briefings.captures(cache.db_path, day)


@router.get("/briefings/edition", response_model=briefs.Edition)
def briefing_edition(day: date, slot: briefs.Slot, version: int = Query(ge=1), cache=Depends(get_cache)):
    return briefings.edition(cache.db_path, day, slot, version)


@router.post("/briefings/preview", response_model=briefs.Preview, dependencies=local_write)
def preview_briefing(body: briefs.BriefingImport, cache=Depends(get_cache)):
    return briefings.preview(cache.db_path, body)


@router.post("/briefings/confirm", response_model=briefs.ImportResult, dependencies=local_write)
def confirm_briefing(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return briefings.confirm(cache.db_path, body.token)


@router.get("/briefings/review")
def briefing_review(day: date, slot: briefs.Slot, version: int = Query(ge=1),
                    revision: int | None = Query(None, ge=1), cache=Depends(get_cache)):
    return briefing_reviews.report(cache.db_path, day, slot, version, revision)


@router.post("/briefings/review/preview", dependencies=local_write)
def preview_review(body: review_schema.Proposal, cache=Depends(get_cache)):
    return briefing_reviews.preview(cache.db_path, body)


@router.post("/briefings/review/confirm", dependencies=local_write)
def confirm_review(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return briefing_reviews.confirm(cache.db_path, body.token)


@router.get("/evidence", response_model=evidence_schema.EvidenceBoard)
def evidence_board(request: Request, day: date,
                   minute: str | None = Query(None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$"),
                   record_id: evidence_schema.RecordId | None = None, cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    return evidence.board(cache.db_path, day, minute, record_id, writable)


@router.get("/evidence/alerts")
def evidence_alerts(as_of: AwareDatetime | None = None, since: AwareDatetime | None = None,
                    cache=Depends(get_cache)):
    return evidence.alerts(cache.db_path, as_of, since)


@router.post("/evidence/preview", response_model=evidence_schema.Preview, dependencies=local_write)
def preview_evidence(body: evidence_schema.Proposal, cache=Depends(get_cache)):
    return evidence.preview(cache.db_path, body)


@router.post("/evidence/confirm", response_model=evidence_schema.Saved, dependencies=local_write)
def confirm_evidence(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return evidence.confirm(cache.db_path, body.token)


@router.get("/focus")
def research_focus(cache=Depends(get_cache)):
    return opportunities.focus(cache.db_path)


@router.get("/opportunities")
def opportunity_board(request: Request, day: date, cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    result = opportunities.board(cache.db_path, day, writable)
    result["can_decide"] = (result["can_edit"] and getattr(request.state, "dashboard_role", None) == "owner"
                            and hasattr(request.app.state, "accounts_db"))
    return result


@router.post("/opportunities/preview", dependencies=local_write)
def preview_opportunity(body: Opportunity, cache=Depends(get_cache)):
    return opportunities.preview(cache.db_path, body)


@router.post("/opportunities/confirm", dependencies=local_write)
def confirm_opportunity(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return opportunities.confirm(cache.db_path, body.token)


@router.get("/coverage")
def research_coverage(request: Request, day: date,
                      minute: str | None = Query(None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$"),
                      cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    return evidence.coverage(cache.db_path, day, minute, writable)


@router.get("/company")
def company_report(request: Request, day: date, asset_id: str,
                   benchmark: Literal["SPY", "QQQ", "VGT", "SMH"] = "SPY",
                   period: str | None = Query(None, min_length=1, max_length=100),
                   minute: str | None = Query(None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$"),
                   cache=Depends(get_cache)):
    writable = getattr(request.state, "dashboard_role", None) != "reader"
    return company.report(cache.db_path, day, minute, asset_id, period, benchmark, writable)


@router.get("/studies")
def studies_board(request: Request, day: date,
                  minute: str | None = Query(None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$"),
                  cache=Depends(get_cache)):
    return studies.board(cache.db_path, day, minute, getattr(request.state, "dashboard_role", None) != "reader")


@router.post("/studies/preview", dependencies=local_write)
def study_preview(body: StudyProposal, cache=Depends(get_cache)):
    return studies.preview(cache.db_path, body)


@router.post("/studies/confirm", dependencies=local_write)
def study_confirm(body: local_actions.Confirmation, cache=Depends(get_cache)):
    return studies.confirm(cache.db_path, body.token)
