"""Point-in-time evidence board and server-bound revision previews."""
from datetime import datetime, time
import json
import sqlite3
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.services import local_actions
from api.services.evidence_notices import NoticesUnavailable, active_notices
from data import briefings, research_evidence as store
from data.research_catalog import UNIVERSE

ASSETS = {key: symbol for key, symbol, _, _ in UNIVERSE}
COMPANIES = {key: symbol for key, symbol, _, name in UNIVERSE if name}
ASSETS.update({"macro:global": "全球宏观", "macro:us": "美国宏观", "macro:cn": "中国宏观"})


def _event_id(item):
    obs = item["observation"]
    key = [item["asset_id"], item["source"], obs["kind"], obs["event_key"], obs["edition"]]
    if obs["kind"] == "macro":
        key.append(obs["phase"])
    elif obs["kind"] == "company":
        key.extend([obs["section"], obs["basis"]])
    else:
        key.extend([obs["sector"], obs["driver"]])
    return uuid5(NAMESPACE_URL, "pios/evidence/"+json.dumps(key)).hex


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


def alerts(path, as_of=None, since=None):
    now = _now()
    cutoff = as_of or now
    if cutoff > now or (since is not None and since > cutoff):
        raise HTTPException(422, "提醒起点不能晚于截止时间，截止时间不能晚于当前时间")
    stamp = _stamp(cutoff)
    try:
        report = active_notices(store.notice_revisions(path, stamp), _stamp(since) if since else None)
    except NoticesUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except (sqlite3.Error, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise HTTPException(409, "证据版本或状态异常，请核对研究库") from exc
    return dict(cutoff=stamp, **report)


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
    obs = item.get("observation")
    if obs and obs["kind"] == "company" and item["asset_id"] not in COMPANIES:
        raise HTTPException(422, "公司研究仅支持研究目录中的上市公司")
    if obs and obs["kind"] == "macro":
        obs["release_at"] = _stamp(proposal.item.observation.release_at)
    if not obs:
        item.pop("observation")
    record_id = _event_id(item) if obs else proposal.id or uuid4().hex
    if proposal.id:
        prior = _query(store.read, path, _stamp(now), proposal.id)
        if not prior or prior[0]["version"] != proposal.previous or prior[0]["asset_id"] != item["asset_id"]:
            raise HTTPException(409, "原版本已变化或研究对象不一致，请刷新")
        if bool(prior[0].get("observation")) != bool(obs) or record_id != proposal.id:
            raise HTTPException(409, "修订不能改变来源、事件、阶段或期次，请另建记录")
    elif obs:
        prior = _query(store.read, path, _stamp(now), record_id)
        if prior:
            raise HTTPException(409, "此来源和事件期次已存在，请在原记录上修订")
    _check_link(path, item)
    token = local_actions.remember(("evidence", path), (record_id, proposal.previous, item))
    return dict(item=item, token=token, version=proposal.previous+1)


def confirm(path, token):
    record_id, previous, item = local_actions.consume(("evidence", path), token)
    _check_link(path, item)
    try:
        return _query(store.append, path, record_id, previous, item, lambda: _stamp(_now()))
    except store.RevisionConflict as exc:
        raise HTTPException(409, "版本或时间已变化，请刷新后重新核对") from exc

def coverage(path, day, minute, writable):
    """Only group versions visible at the requested cutoff. Never infer releases."""
    data = board(path, day, minute, None, writable)
    calendar = {}
    sectors = {s: [] for s in ("AI", "设备", "DRAM", "NAND", "HDD")}
    for row in data.pop("rows"):
        obs = row.get("observation")
        if not obs or obs["kind"] == "company":
            continue
        if obs["kind"] == "industry":
            sectors[obs["sector"]].append(row)
            continue
        key = (obs["release_at"], row["asset_id"], obs["event_key"])
        event = calendar.setdefault(key, dict(release_at=key[0], asset_id=key[1], event_key=key[2],
                                             consensus=[], initial=[], revision=[], reaction=[]))
        event[obs["phase"]].append(row)
    def order(row):
        return (row["published_at"], row["observation"]["edition"], row["id"])
    for rows in sectors.values():
        rows.sort(key=order, reverse=True)
    for event in calendar.values():
        for phase in ("consensus", "initial", "revision", "reaction"):
            event[phase].sort(key=order)
    return dict(**data, calendar=[calendar[k] for k in sorted(calendar, reverse=True)], sectors=sectors)
