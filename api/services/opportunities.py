"""Local, previewed research only. No budget reservation or order submission."""
from datetime import datetime, time
import sqlite3

from fastapi import HTTPException

from analysis.opportunities import expected_prices
from api.schemas.briefings import SGT
from api.services import local_actions
from data import opportunities as store
from data.research_catalog import UNIVERSE

ASSETS = {key: symbol for key, symbol, _, _ in UNIVERSE}


def _now():
    return datetime.now(SGT)


def _stamp():
    return _now().isoformat(timespec="microseconds")


def board(path, day, writable):
    now = _now()
    cutoff = min(now, datetime.combine(day, time.max, tzinfo=SGT))
    try:
        rows = store.history(path, cutoff.isoformat(timespec="microseconds"))
    except sqlite3.Error as exc:
        raise HTTPException(409, "机会池暂不可读，请检查本地数据库") from exc
    return dict(assets=ASSETS, rows=rows, can_edit=writable and day == now.date())


def preview(path, proposal):
    if proposal.asset_id not in ASSETS:
        raise HTTPException(422, "请选择研究目录内的对象")
    if proposal.as_of > _now().date():
        raise HTTPException(422, "观察日不能晚于今天")
    snapshot = dict(item=proposal.model_dump(mode="json"), result=expected_prices(proposal.estimate))
    token = local_actions.remember(("opportunity", path), snapshot)
    return dict(**snapshot, token=token)


def confirm(path, token):
    snapshot = local_actions.consume(("opportunity", path), token)
    try:
        return store.append(path, snapshot, _stamp)
    except store.Conflict as exc:
        raise HTTPException(409, "该标的在此期限已有新版本，请刷新后重新核对") from exc
    except sqlite3.Error as exc:
        raise HTTPException(409, "机会池写入失败，请检查本地数据库") from exc


def focus(path):
    now = _now()
    try:
        evidence, items = store.focus_snapshot(path, now.isoformat(timespec="microseconds"))
    except sqlite3.Error as exc:
        raise HTTPException(409, "研究摘要暂不可读，请检查本地数据库") from exc
    rows = {}

    def entry(key):
        return rows.setdefault(key, dict(asset_id=key, symbol=ASSETS[key], categories=[], evidence_count=0, due={}))

    for item in items:
        if item["asset_id"] in ASSETS:
            entry(item["asset_id"])["due"][item["horizon"]] = item["due"]
    for record in evidence:
        if record["asset_id"] not in ASSETS:
            continue
        row = entry(record["asset_id"])
        row["evidence_count"] += 1
        categories = row["categories"]
        if (record["status"] == "current" and record["reliability"] != "unverified"
                and record["category"] not in categories):
            categories.append(record["category"])
    return dict(day=now.date(), rows=list(rows.values()))
