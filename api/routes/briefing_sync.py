"""Mounted only inside the local receiver. Never registered on the dashboard."""
from fastapi import APIRouter, Depends, HTTPException, Request

from api.dependencies import local_write, private_response
from api.schemas.briefing_sync import Export
from api.services import briefings, local_actions


def require_owner(request: Request):
    if getattr(request.state, "dashboard_role", None) != "owner":
        raise HTTPException(403, "owner_required")


router = APIRouter(dependencies=[*local_write, Depends(private_response), Depends(require_owner)])


@router.post("/authorize")
def authorize():
    return {"role": "owner"}


@router.post("/preview")
def preview(request: Request, body: Export):
    result = briefings.preview(request.app.state.target, body, sync=True)
    result.pop("item")
    return result


@router.post("/confirm")
def confirm(request: Request, body: local_actions.Confirmation):
    request.app.state.authorize()
    return briefings.confirm(request.app.state.target, body.token, sync=True)
