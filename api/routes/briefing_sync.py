"""Mounted only inside the local receiver. Never registered on the dashboard."""
from fastapi import APIRouter, Body, Depends, HTTPException, Request

from api.dependencies import local_write, private_response
from api.schemas.briefing_sync import Capture, Export
from api.services import briefings, local_actions


def require_owner(request: Request):
    if request.url.path != "/authorize" and (
            request.url.path.startswith("/capture/") != getattr(request.app.state, "capture_only", False)):
        raise HTTPException(403, "wrong_tier")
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


@router.post("/capture/preview")
def preview_capture(request: Request, raw: str = Body()):
    capture = Capture.model_validate_json(raw)
    if capture.source not in request.app.state.allowed_sources:
        raise HTTPException(403, "unauthorized_source")
    return briefings.preview_capture(request.app.state.target, raw.encode())


@router.post("/capture/confirm")
def confirm_capture(request: Request, body: local_actions.Confirmation):
    request.app.state.authorize()
    return briefings.confirm_capture(request.app.state.target, body.token, request.app.state.authorize)
