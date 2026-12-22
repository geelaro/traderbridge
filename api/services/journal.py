"""Owner's private journal. Principles are versioned text only, never executable."""
from datetime import datetime

from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.services import local_actions
from data import account_ledger as ledger


def _now():
    return datetime.now(SGT)


def board(path):
    if not path.exists():
        raise HTTPException(409, "请先登记分户账户")
    with ledger.transaction(path) as db:
        return dict(today=_now().date(), history=ledger.journal(db))


def _check(db, item, today):
    rule = item["kind"] == "rule"
    day = today if rule else item["day"]
    if day > today:
        raise HTTPException(422, "日记日期不能晚于今天")
    key = item["subject"] if rule else day
    rows = [r for r in ledger.journal(db) if r["kind"] == item["kind"] and r["subject"] == key]
    if item["previous"] != len(rows):
        raise HTTPException(409, "已有新版本，请刷新后重试")
    source = item.get("restore")
    review_id = item["review_id"]
    if source is not None:
        if source >= len(rows):
            raise HTTPException(422, "请选择更早的原则版本")
        review_id = rows[-source]["review_id"]
    review = None
    if review_id:
        history = ledger.opportunity_reviews(db)
        review = next((r for r in history if r["id"] == review_id), None)
        if not review:
            raise HTTPException(404, "所选复盘不存在")
        if rule and source is None:
            chain = ("asset", "horizon", "opportunity_version")
            if any(r["id"] > review_id and all(r[k] == review[k] for k in chain) for r in history):
                raise HTTPException(409, "复盘已修订，请选择最新提案")
    text = review["snapshot"]["note"]["proposal"] if rule else item["text"]
    if not text:
        raise HTTPException(422, "所选复盘没有原则提案")
    if rule and rows and rows[0]["snapshot"]["text"] == text:
        raise HTTPException(409, "该原则内容与现行版本相同")
    return {**item, "review_id": review_id, "effective": day, "subject": key, "text": text}


def preview(path, body):
    if not path.exists():
        raise HTTPException(409, "请先登记分户账户")
    item = body.model_dump(mode="json")
    with ledger.transaction(path) as db:
        snap = _check(db, item, _now().date().isoformat())
    token = local_actions.remember(("journal", path), (item, snap))
    return dict(token=token, **snap)


def confirm(path, body):
    item, snap = local_actions.consume(("journal", path), body.token)
    if body.approve != (item["kind"] == "rule"):
        raise HTTPException(422, "批准或恢复原则须单独确认")
    with ledger.transaction(path, write=True) as db:
        now = _now()
        if snap != _check(db, item, now.date().isoformat()):
            raise HTTPException(409, "日期或提案已变化，请重新预览")
        key = ledger.append_journal(db, dict(snap, approved=body.approve), now.isoformat())
    return dict(id=key, version=snap["previous"]+1)
