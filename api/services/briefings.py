"""Preview and confirm only. No retrieval, scheduling, delivery or broker access."""
from datetime import datetime
import sqlite3
from hashlib import sha256
import json

from fastapi import HTTPException

from analysis.briefing_delta import content_digest
from api.schemas.briefings import SGT
from api.services import local_actions
from data import briefings, briefing_captures


def _query(fn, *args):
    try:
        return fn(*args)
    except briefings.SyncConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(409, "简报库不可用，请检查本机数据库权限或稍后重试") from exc


def history(path, day, can_import):
    return dict(day=day, can_import=can_import, rows=_query(briefings.history, path, day.isoformat()))


def edition(path, day, slot, version):
    row = _query(briefings.edition, path, day.isoformat(), slot, version)
    if not row:
        raise HTTPException(404, "未找到该日期、时段和版本的简报")
    return row


def preview(path, body, *, sync=False):
    digest = content_digest(body.content)
    item = dict(day=body.day.isoformat(), slot=body.slot, source=body.source,
                event_at=body.event_at.isoformat(), content=body.content, digest=digest,
                acquired_at=body.acquired_at.astimezone(SGT).isoformat(timespec="microseconds"))
    if sync:
        item["sync"] = body.model_dump(mode="json", exclude={"content"})
        item["fingerprint"] = sha256(json.dumps(item["sync"], sort_keys=True).encode()).hexdigest()
    state = _query(briefings.inspect_import, path, item)
    done = state.get("mapped", state["duplicate"])
    kind = "briefing_sync" if sync else "briefings"
    token = None if done else local_actions.remember((kind, path), (item, state))
    return dict(**state, token=token, digest=digest, item=body)


def confirm(path, token, *, sync=False):
    kind = "briefing_sync" if sync else "briefings"
    item, expected = local_actions.consume((kind, path), token)
    try:
        return _query(briefings.append, path, item, expected, datetime.now(SGT).isoformat())
    except briefings.PreviewChanged as exc:
        raise HTTPException(409, "简报版本或晨报基线已变化，请返回重新预览") from exc


def captures(path, day):
    return _query(briefing_captures.history, path, day.isoformat())


def preview_capture(path, raw):
    state = _query(briefing_captures.inspect, path, raw)
    token = None if state["mapped"] else local_actions.remember(("capture", path), raw)
    return dict(state, token=token)


def confirm_capture(path, token, authorize):
    raw = local_actions.consume(("capture", path), token)
    return _query(briefing_captures.inspect, path, raw, True, authorize)
