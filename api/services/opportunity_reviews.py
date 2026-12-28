"""Owner-only learning notes. Strategy proposals are inert, never executable."""
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.services import decisions, local_actions, opportunities
from data import account_ledger as ledger, opportunities as pool


def _now():
    return datetime.now(SGT)


def _key(note):
    return note["asset_id"], note["horizon"], note["opportunity_version"]


def _cases(db, source, now, reviews, target=None):
    cases = {}
    for opp in pool.history(source, now.isoformat(timespec="microseconds")):
        item = opp["item"]
        key = item["asset_id"], item["horizon"], opp["version"]
        if target and key != target:
            continue
        cases[key] = dict(opportunity=opp, symbol=opportunities.ASSETS.get(key[0], key[0]),
                          links=[], traded=False)
    unavailable = set()

    def linked_case(key, original):
        case = cases.get(key)
        if not case or case["opportunity"] != original:
            unavailable.add(key)
            return None
        return case

    for row in reviews:
        snap = row["snapshot"]
        linked_case(_key(snap["note"]), snap["case"]["opportunity"])
    events = defaultdict(list)
    for row in ledger.sim_events(db):
        if row["plan_id"] is not None:
            events[row["plan_id"]].append(row)
    plans = defaultdict(list)
    for row in ledger.sim_plans(db):
        plans[row["decision_id"]].append(row)
    for decision in ledger.decisions(db):
        snap = decision["snapshot"]
        key = _key(snap["action"])
        if target and key != target:
            continue
        case = linked_case(key, snap["opportunity"])
        if not case:
            continue
        for plan in plans.get(decision["id"], [None]):
            rows = events[plan["id"]] if plan else []
            case["traded"] |= any(row["kind"] == "fill" for row in rows)
            case["links"].append(dict(decision=decision, plan=plan, events=rows))
    for key in unavailable:
        cases.pop(key, None)
    return cases, unavailable


def _week(rows, day):
    start = day - timedelta(days=day.weekday())
    end = date.fromordinal(min(date.max.toordinal(), start.toordinal()+6))
    latest = {}
    for row in rows:
        if start.isoformat() <= row["recorded_at"][:10] <= end.isoformat():
            latest.setdefault(_key(row["snapshot"]["note"]), row)
    cases = list(latest.values())
    return dict(start=start, end=end, ids=[r["id"] for r in cases],
                traded=sum(r["snapshot"]["case"]["traded"] for r in cases),
                pending=sum(r["snapshot"]["note"]["outcome"] == "pending" for r in cases),
                proposals=sum(bool(r["snapshot"]["proposal_status"]) for r in cases))


def board(path, source, day=None):
    now = _now()
    if not path.exists() and not path.is_symlink():
        return dict(today=now.date(), cases=[], history=[], unavailable=0,
                    week=_week([], day or now.date()), ledger_present=False)
    with ledger.transaction(path) as db:
        rows = ledger.opportunity_reviews(db)
        cases, unavailable = _cases(db, source, now, rows)
    return dict(today=now.date(), cases=list(cases.values()), history=rows, unavailable=len(unavailable),
                week=_week(rows, day or now.date()))


def _review(db, source, note, now):
    key = _key(note)
    rows = ledger.opportunity_reviews(db, key)
    if note["previous"] != (rows[0]["version"] if rows else 0):
        raise HTTPException(409, "复盘已有新版本，请刷新后重试")
    cases, unavailable = _cases(db, source, now, rows, key)
    if key in unavailable:
        raise HTTPException(409, "原始机会缺失或与账本快照不一致，请核对研究库")
    case = cases.get(key)
    if not case:
        raise HTTPException(404, "未找到对应的机会版本")
    today = now.date().isoformat()
    if today < case["opportunity"]["item"]["due"] and note["outcome"] != "pending":
        raise HTTPException(422, "未到目标日，结果须保持待验证")
    if note.get("realized_scenario"):
        opp = case["opportunity"]
        if (note["outcome"] == "pending" or not opp["item"].get("estimate")
                or opp["recorded_at"][:10] >= opp["item"]["due"]):
            raise HTTPException(422, "仅限到期前已记录三情景且结果已核实的机会")
    return dict(note=note, case=case, actor="owner", day=today,
                proposal_status="pending" if note["proposal"] else None)


def preview(path, source, body):
    with ledger.transaction(path) as db:
        snap = _review(db, source, body.model_dump(mode="json"), _now())
    token = local_actions.remember(("opportunity_review", path, source), snap)
    return dict(token=token, **snap)


def confirm(path, source, token):
    saved = local_actions.consume(("opportunity_review", path, source), token)
    with decisions.guarded_write(path, source) as db:
        now = _now()
        current = _review(db, source, saved["note"], now)
        if current != saved:
            raise HTTPException(409, "决策、成交或日期已变化，请重新预览")
        key = ledger.append_opportunity_review(db, current, now.isoformat())
    return dict(id=key, version=saved["note"]["previous"]+1)
