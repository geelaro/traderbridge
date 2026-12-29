"""Position reviews and read-only decision card examples."""

from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from api.dependencies import get_cache, get_config, get_provider, local_write, private_response
from api.schemas.holdings import Review, ReviewBook
from api.schemas.research import CardValuationsResponse, DecisionCardsResponse
from api.services import cycle_reviews, reviews
from data import DataProvider

router = APIRouter()
_CARD_DIR = Path(__file__).resolve().parents[2] / "docs" / "decision-cards"
_CARD_STEM = "portfolio-decision-cards"
_CARD_MIME = {"html": "text/html", "pdf": "application/pdf", "zip": "application/zip"}


@router.get("/examples/decision-cards", response_model=DecisionCardsResponse)
def decision_cards() -> dict:
    files = []
    for suffix in _CARD_MIME:
        path = _CARD_DIR / f"{_CARD_STEM}.{suffix}"
        available = path.is_file()
        files.append({
            "format": suffix, "name": path.name, "available": available,
            "size_bytes": path.stat().st_size if available else None,
            "url": f"/api/v1/examples/decision-cards/{suffix}" if available else None,
        })
    return {"files": files}


@router.get("/decision-cards/sources", dependencies=[Depends(private_response)])
def review_sources(request: Request):
    path = getattr(request.app.state, "accounts_db", None)
    if path is None or getattr(request.state, "dashboard_role", None) != "owner":
        return {"enabled": False, "accounts": []}
    return {"enabled": True, "accounts": cycle_reviews.sources(path)}


@router.get("/decision-cards/cycles", dependencies=[Depends(private_response)])
def cycle_cards(request: Request, target_date: date | None = Query(default=None, alias="date"),
                config=Depends(get_config), cache=Depends(get_cache), provider=Depends(get_provider)):
    report = cycle_reviews.book(config, cache, target_date or date.today(), provider)
    report["writable"] = getattr(request.state, "dashboard_role", None) != "reader"
    return report


@router.get("/decision-cards", response_model=ReviewBook, dependencies=[Depends(private_response)])
def review_cards(target_date: date | None = Query(default=None, alias="date"),
                 config=Depends(get_config), cache=Depends(get_cache)):
    return reviews.book(config, cache, target_date or date.today())


@router.post("/decision-cards", dependencies=local_write)
def save_review(request: Request, change: Review, cache=Depends(get_cache)):
    service = reviews if change.cycle_id is None else cycle_reviews
    service.save(cache, change, accounts_db=getattr(request.app.state, "accounts_db", None))
    return {"message": "已保存复盘"}


@router.get("/decision-cards/valuations", response_model=CardValuationsResponse, dependencies=[Depends(private_response)])
def valuations(target_date: date | None = Query(default=None, alias="date"),
               config=Depends(get_config),
               provider: DataProvider = Depends(get_provider), cache=Depends(get_cache)):
    return reviews.valuations(cache, target_date or date.today(), provider, config)


@router.get("/examples/decision-cards/{format}")
def decision_card_file(format: Literal["html", "pdf", "zip"]) -> FileResponse:
    path = _CARD_DIR / f"{_CARD_STEM}.{format}"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="决策卡文件不存在")
    return FileResponse(
        path, media_type=_CARD_MIME[format], filename=path.name,
        content_disposition_type="inline" if format == "html" else "attachment",
    )
