"""Point-in-time evidence board and server-bound revision previews."""
from datetime import datetime, time
import sqlite3
from uuid import uuid4

from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.services import local_actions
from data import briefings, research_evidence as store
from data.research_catalog import UNIVERSE

ASSETS = {key: symbol for key, symbol, _, _ in UNIVERSE}


def _now():
    return datetime.now(SGT)


def _stamp(value):
    return value.astimezone(SGT).isoformat(timespec="microseconds")


def _query(fn, *args):
    try:
        return fn(*args)
    except sqlite3.Error as exc:
        raise HTTPException(409, "研究证据库不可用，请检查本地数据库权限") from exc


def board(path, day, minute, record_id, writable):
    now = _now()
    end = time.max if minute is None else time.fromisoformat(minute).replace(second=59, microsecond=999999)
    cutoff = min(now, datetime.combine(day, end, tzinfo=SGT))
    rows = _query(store.read, path, _stamp(cutoff), record_id)
    return dict(cutoff=cutoff, can_edit=writable and day == now.date() and minute is None,
                assets=ASSETS, rows=rows)


def _check_link(path, item):
    ref = item["briefing"]
    if ref:
        edition = _query(briefings.edition, path, ref["day"], ref["slot"], ref["version"])
        if not edition or edition["acquired_at"] > item["acquired_at"]:
            raise HTTPException(422, "简报版本不存在或晚于本条证据的获取时间")


def preview(path, proposal):
    now = _now()
    item = proposal.item.model_dump(mode="json")
    if item["asset_id"] not in ASSETS:
        raise HTTPException(422, "请选择研究目录内的对象")
    for field in ("event_at", "published_at", "acquired_at"):
        item[field] = _stamp(getattr(proposal.item, field))
    if item["acquired_at"] > _stamp(now):
        raise HTTPException(422, "获取时间不能晚于当前时间")
    if proposal.id:
        prior = _query(store.read, path, _stamp(now), proposal.id)
        if not prior or prior[0]["version"] != proposal.previous or prior[0]["asset_id"] != item["asset_id"]:
            raise HTTPException(409, "原版本已变化或研究对象不一致，请刷新")
    _check_link(path, item)
    token = local_actions.remember(("evidence", path), (proposal.id or uuid4().hex, proposal.previous, item))
    return dict(item=item, token=token, version=proposal.previous+1)


def confirm(path, token):
    record_id, previous, item = local_actions.consume(("evidence", path), token)
    _check_link(path, item)
    try:
        return _query(store.append, path, record_id, previous, item, lambda: _stamp(_now()))
    except store.RevisionConflict as exc:
        raise HTTPException(409, "版本或时间已变化，请刷新后重新核对") from exc
