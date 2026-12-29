"""Owner-only decisions, opportunity reviews and journal."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends

from api.dependencies import get_cache, local_write, owner_book
from api.schemas import journal as journal_schema
from api.schemas.decisions import Confirm, Decision, Horizon, SizeRequest
from api.schemas.opportunity_reviews import Review
from api.schemas.continuous import Review as ContinuousReview
from api.services import comparison, continuous, decisions, journal, local_actions, opportunity_reviews, position_size

router = APIRouter()


@router.get("/decisions/comparison")
def compare_opportunities(path=Depends(owner_book), cache=Depends(get_cache)):
    return comparison.board(path, cache.db_path)


@router.get("/decisions")
def decision_board(asset_id: str, horizon: Horizon, path=Depends(owner_book), cache=Depends(get_cache)):
    return decisions.board(path, cache.db_path, asset_id, horizon)


@router.get("/decisions/continuous")
def continuous_options(asset_id: str, horizon: Horizon, path=Depends(owner_book), cache=Depends(get_cache)):
    return continuous.options(path, cache.db_path, asset_id, horizon)


@router.post("/decisions/continuous", dependencies=local_write)
def continuous_sizing(body: ContinuousReview, path=Depends(owner_book), cache=Depends(get_cache)):
    return continuous.preview(path, cache.db_path, body)


@router.post("/decisions/continuous/confirm", dependencies=local_write)
def confirm_continuous(body: local_actions.Confirmation, path=Depends(owner_book), cache=Depends(get_cache)):
    return continuous.confirm(path, cache.db_path, body.token)


@router.post("/decisions/size", dependencies=local_write)
def size_decision(body: SizeRequest, path=Depends(owner_book), cache=Depends(get_cache)):
    return position_size.preview(path, cache.db_path, body)


@router.post("/decisions/preview", dependencies=local_write)
def preview_decision(body: Decision, path=Depends(owner_book), cache=Depends(get_cache)):
    return decisions.preview(path, cache.db_path, body)


@router.post("/decisions/confirm", dependencies=local_write)
def confirm_decision(body: Confirm, path=Depends(owner_book), cache=Depends(get_cache)):
    return decisions.confirm(path, cache.db_path, body)


@router.get("/opportunity-reviews")
def review_board(day: date | None = None, path=Depends(owner_book), cache=Depends(get_cache)):
    return opportunity_reviews.board(path, cache.db_path, day)


@router.post("/opportunity-reviews/preview", dependencies=local_write)
def preview_review(body: Review, path=Depends(owner_book), cache=Depends(get_cache)):
    return opportunity_reviews.preview(path, cache.db_path, body)


@router.post("/opportunity-reviews/confirm", dependencies=local_write)
def confirm_review(body: local_actions.Confirmation, path=Depends(owner_book), cache=Depends(get_cache)):
    return opportunity_reviews.confirm(path, cache.db_path, body.token)


@router.get("/journal")
def journal_board(path=Depends(owner_book)):
    return journal.board(path)


@router.get("/journal/report")
def journal_report(period: Literal["week", "month", "quarter", "year"], day: date | None = None,
                   path=Depends(owner_book)):
    return journal.report(path, period, day)


@router.post("/journal/preview", dependencies=local_write)
def preview_journal(body: journal_schema.Diary | journal_schema.Rule, path=Depends(owner_book)):
    return journal.preview(path, body)


@router.post("/journal/confirm", dependencies=local_write)
def confirm_journal(body: journal_schema.Confirmation, path=Depends(owner_book)):
    return journal.confirm(path, body)
