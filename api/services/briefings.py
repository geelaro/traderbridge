"""Preview and confirm only. No retrieval, scheduling, delivery or broker access."""
from datetime import datetime
from hashlib import sha256
import sqlite3

from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.services import local_actions
from data import briefings


def _query(fn, *args):
    try:
        return fn(*args)
    except sqlite3.Error as exc:
        raise HTTPException(409, "简报库不可用，请检查本机数据库权限或稍后重试") from exc


def history(path, day, can_import):
    return dict(day=day, can_import=can_import, rows=_query(briefings.history, path, day.isoformat()))


def edition(path, day, slot, version):
    row = _query(briefings.edition, path, day.isoformat(), slot, version)
    if not row:
        raise HTTPException(404, "未找到该日期、时段和版本的简报")
    return row


def preview(path, body):
    text = body.content.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    digest = sha256(text.encode("utf-8")).hexdigest()
    item = dict(day=body.day.isoformat(), slot=body.slot, source=body.source,
                event_at=body.event_at.isoformat(), content=body.content, digest=digest,
                acquired_at=body.acquired_at.astimezone(SGT).isoformat(timespec="microseconds"))
    state = _query(briefings.inspect_import, path, item)
    token = None if state["duplicate"] else local_actions.remember(("briefings", path), (item, state))
    return dict(**state, token=token, digest=digest, item=body)


def confirm(path, token):
    item, expected = local_actions.consume(("briefings", path), token)
    try:
        return _query(briefings.append, path, item, expected, datetime.now(SGT).isoformat())
    except briefings.PreviewChanged as exc:
        raise HTTPException(409, "简报版本或晨报基线已变化，请返回重新预览") from exc
