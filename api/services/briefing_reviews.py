"""Review actual editions, never silently rebase a saved midday assessment."""
from contextlib import contextmanager
from datetime import datetime
import sqlite3

from fastapi import HTTPException

from analysis.briefing_delta import CHECKS, FIELDS, compare, suggestions
from api.schemas.briefings import SGT
from api.services import local_actions
from data import briefing_reviews as store


@contextmanager
def _transaction(path, write=False):
    try:
        with store.transaction(path, write=write) as db:
            yield db
    except sqlite3.Error as exc:
        raise HTTPException(409, "简报核对记录暂不可用，请稍后重试") from exc


def _load(db, day, slot, version):
    row = store.edition(db, day, slot, version)
    if not row:
        raise HTTPException(404, "未找到指定简报版本")
    morning = store.edition(db, day, "08:00", row["baseline"]) if row["baseline"] else None
    if row["baseline"] and not morning:
        raise HTTPException(409, "原晨报版本不可用，请检查归档")
    return row, morning, store.review(db, row), store.review(db, morning)


def _number(review):
    return review["revision"] if review else 0


def report(path, day, slot, version, revision=None):
    with _transaction(path) as db:
        row, morning, latest, base = _load(db, day.isoformat(), slot, version)
        selected = store.review(db, row, revision) if revision else latest
        if revision and not selected:
            raise HTTPException(404, "指定核对版本不存在")
        if selected:
            frozen = selected["morning_revision"]
            base = store.review(db, morning, frozen) if frozen else None
        delta = None if slot == "08:00" else compare(morning["content"] if morning else None, row["content"])
        return dict(previous=_number(latest), selected=selected, baseline=row["baseline"],
                    morning_revision=_number(store.review(db, morning)), morning_check=base,
                    checks=list(CHECKS), fields=list(FIELDS), draft=suggestions(row["content"]), delta=delta)


def _validate(db, proposal):
    ref = proposal.edition
    row, morning, latest, base = _load(db, ref.day.isoformat(), ref.slot, ref.version)
    if proposal.previous != _number(latest) or proposal.morning_revision != _number(base):
        raise HTTPException(409, "本次核对或晨报检查已更新，请刷新后重试")
    outcome = proposal.assessment.outcome
    if ref.slot == "08:00":
        allowed = {"morning"}
    elif not morning:
        allowed = {"missing_baseline"}
    else:
        allowed = {"changed", "unchanged", "uncovered", "failed"}
        if outcome == "changed" and compare(morning["content"], row["content"])["state"] == "same":
            raise HTTPException(422, "两版原文没有增量，不能登记实质变化")
    if outcome not in allowed:
        raise HTTPException(422, "核对结论与时段或晨报基线不符")
    return row, morning, base


def preview(path, proposal):
    with _transaction(path) as db:
        snapshot = _validate(db, proposal)
    token = local_actions.remember(("briefing-review", path), (proposal, snapshot))
    return dict(token=token, revision=proposal.previous+1, assessment=proposal.assessment,
                morning_revision=proposal.morning_revision, morning_check=snapshot[2])


def confirm(path, token):
    proposal, snapshot = local_actions.consume(("briefing-review", path), token)
    with _transaction(path, write=True) as db:
        row, morning, base = _validate(db, proposal)
        if (row, morning, base) != snapshot:
            raise HTTPException(409, "原始资料已变化，请重新核对")
        number = proposal.previous + 1
        payload = dict(assessment=proposal.assessment.model_dump(mode="json"),
                       morning_revision=_number(base), digest=row["digest"],
                       baseline_digest=morning["digest"] if morning else None)
        store.append(db, row, number, datetime.now(SGT).isoformat(), payload)
    return dict(revision=number)
