"""Manual long scenarios. Checks only record the result and return an on-screen alert."""
from decimal import Decimal
from datetime import datetime, timedelta
from importlib import import_module
import json

from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.schemas.sim_plans import Terms
from api.services import decisions, local_actions, position_size
from data import account_ledger as ledger


def _in_band(body, price):
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1:
            raise RuntimeError("unsupported plan API")
        hit = core.check_long_band(exit_price=body.exit_price, support=body.support, lower=body.lower,
                                   entry=body.entry, resistance=body.resistance, quote=price)
        if type(hit) is not bool:
            raise RuntimeError("invalid trigger result")
        return hit
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "模拟计划需要兼容的 pios_core 0.2.0 或更新版本") from exc


def _commitments(db, reservation_id, exclude=None):
    prior, versions = [], []
    for row in ledger.sim_plans(db):
        snap = row["snapshot"]
        if snap["reservation_id"] != reservation_id:
            continue
        events = ledger.sim_events(db, plan_id=row["id"])
        if any(e["snapshot"]["event"].get("reason") == "invalidation" for e in events):
            raise HTTPException(409, "该预算已记录基本面证伪，请重新研究并申请新预算")
        if row["id"] == exclude:
            continue
        latest = events[-1] if events else None
        report = latest["snapshot"]["report"] if latest else dict(
            filled=0, remaining=snap["sizing"]["quantity"], spent="0")
        terms = snap["terms"]
        prior.append((terms["entry"], terms["exit_price"], terms["cost"],
                      report["filled"], report["remaining"], report["spent"]))
        versions.append((row["id"], latest["id"] if latest else 0, terms["risk_pct"]))
    return prior, versions


def _snapshot(db, source, body, plan_id=None):
    ctx = decisions._context(db, source, body.asset_id, body.horizon, latest_only=True)
    capital, reservation = decisions.current_budget(ctx, body)
    scope = json.loads(ledger.wealth_version(db)["plan"])["scope"]
    if scope.get(body.account_id) != "invest":
        raise HTTPException(409, "请选择当前估值中的投资账户")
    decision = ctx["history"][0]["snapshot"]
    prior, versions = _commitments(db, reservation["id"], plan_id)
    if prior and body.planned_quantity is None:
        raise HTTPException(409, "追加计划须指定分配股数")
    sizing = position_size.calculate(body, capital, reservation, prior)
    if any(Decimal(body.risk_pct) != Decimal(rate) for _, _, rate in versions):
        raise HTTPException(409, "同一预算的模拟计划须使用相同风险比例")
    _in_band(body, body.entry)
    return dict(terms=body.model_dump(mode="json", exclude_none=True), sizing=sizing, direction="long",
                simulation_only=True, symbol=ctx["symbol"], expires=decision["action"]["expires"],
                valuation_day=ctx["valuation_day"], reservation_id=reservation["id"],
                budget_version=ctx["budget_version"], wealth_version=ctx["wealth_version"])


def preview(path, source, body):
    with ledger.transaction(path) as db:
        snapshot = _snapshot(db, source, body)
        _, versions = _commitments(db, snapshot["reservation_id"])
    token = local_actions.remember(("sim_plan", path, source), (snapshot, versions))
    return dict(token=token, **snapshot)


def confirm(path, source, token):
    saved, versions = local_actions.consume(("sim_plan", path, source), token)
    with decisions.guarded_write(path, source) as db:
        if _commitments(db, saved["reservation_id"])[1] != versions:
            raise HTTPException(409, "模拟预算占用已变化，请重新预览")
        current = _snapshot(db, source, Terms.model_validate(saved["terms"]))
        if saved != current:
            raise HTTPException(409, "模拟计划已变化，请重新预览")
        stamp = datetime.now(SGT).isoformat()
        key = ledger.save_sim_plan(db, current, stamp)
    return dict(id=key, recorded_at=stamp, **current)


def history(path, decision_id):
    if not path.exists():
        return []
    with ledger.transaction(path) as db:
        result = []
        for row in ledger.sim_plans(db, decision_id=decision_id):
            events = ledger.sim_events(db, plan_id=row["id"])
            result.append(dict(row, checks=ledger.sim_checks(db, row["id"]),
                               order_ref=events[0]["ref"] if events else None))
        return result


def check(path, source, plan_id, observation):
    with decisions.guarded_write(path, source) as db:
        rows = ledger.sim_plans(db, plan_id)
        if not rows:
            raise HTTPException(404, "模拟计划不存在")
        saved = rows[0]["snapshot"]
        terms = Terms.model_validate(saved["terms"])
        now = datetime.now(SGT)
        price_time = observation.observed_at.astimezone(SGT)
        result = dict(simulation_only=True, observation=observation.model_dump(mode="json"))
        try:
            if _snapshot(db, source, terms, plan_id) != saved:
                raise HTTPException(409, "计划依据或仓位已变化")
            if (price_time.date() != now.date() or price_time < datetime.fromisoformat(rows[0]["recorded_at"])
                    or not timedelta(0) <= now - price_time <= timedelta(minutes=15)):
                raise HTTPException(409, "须提供计划建立后、当日且最近 15 分钟内的报价")
            hit = _in_band(terms, observation.price)
            if Decimal(observation.price) <= Decimal(terms.exit_price):
                raise HTTPException(409, "触及价格止损，暂停入场。基本面证伪须独立判断")
            result.update(status="alert" if hit else "waiting",
                          reason="已进入计划区间，仅提醒" if hit else "未进入计划区间")
        except HTTPException as exc:
            result.update(status="blocked", reason=exc.detail, code=exc.status_code)
        stamp = now.isoformat()
        key = ledger.save_sim_check(db, plan_id, result, stamp)
    return dict(id=key, plan_id=plan_id, recorded_at=stamp, **result)


def _notice_core():
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not callable(core.sim_notice_runs):
            raise AttributeError
    except (ImportError, AttributeError) as exc:
        raise HTTPException(503, "模拟提醒需要 pios_core 0.13.0 或更新版本") from exc
    return core


def _notice_runs(core, rows):
    checks = []
    for row in rows:
        snap = row["snapshot"]
        if snap["simulation_only"] is not True or datetime.fromisoformat(row["recorded_at"]).tzinfo is None:
            raise ValueError
        checks.append((row["id"], snap["status"], snap.get("code"), snap["reason"]))
    runs = core.sim_notice_runs(checks)
    return checks, runs


def notices(path, plan_id, after=0, through=None):
    """Replay archived transitions only. Never re-evaluate or authorize a trade."""
    core = _notice_core()
    try:
        if not path.exists():
            raise HTTPException(404, "模拟计划不存在")
        with ledger.transaction(path) as db:
            rows = ledger.sim_notice_history(db, plan_id, through)
        if rows is None:
            raise HTTPException(404, "模拟计划不存在")
        cursor = rows[-1]["id"] if rows else 0
        if (through is not None and cursor != through) or (after and not any(r["id"] == after for r in rows)):
            raise HTTPException(422, "检查编号不属于该计划或超出查询范围")
        checks, runs = _notice_runs(core, rows)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise HTTPException(409, "模拟检查归档异常，请核对检查历史") from exc

    started, ended = [], []
    for start, last, end in runs:
        first_id, status, code, reason = checks[start]
        if first_id > after:
            started.append(dict(first_id=first_id, last_id=checks[last][0], count=last-start+1,
                                first_at=rows[start]["recorded_at"], last_at=rows[last]["recorded_at"],
                                status=status, code=code, reason=reason))
        if end is not None and checks[end][0] > after:
            ended.append(dict(first_id=first_id, ended_at_id=checks[end][0]))
    return dict(simulation_only=True, historical=True, plan_id=plan_id, after=after,
                cursor=cursor, started=started, ended=ended)


def notice_feed(path, after=0, through=None, limit=100):
    """Report transitions across plans without loading their complete histories."""
    core = _notice_core()
    if not path.exists() and not path.is_symlink():
        if after or through:
            raise HTTPException(422, "检查编号不存在或超出查询范围")
        return dict(simulation_only=True, historical=True, after=0, cursor=0,
                    through=0, has_more=False, events=[], ledger_present=False)
    try:
        with ledger.transaction(path) as db:
            page = ledger.sim_notice_page(db, after, through, limit)
        if page is None:
            raise HTTPException(422, "检查编号不存在或超出查询范围")
        cursor, through, groups = page
        events = []
        for plan_id, rows in groups.items():
            checks, runs = _notice_runs(core, rows)
            # One check can end a previous notice and start a different one.
            changes = {}
            for start, last, end in runs:
                if checks[start][0] > after:
                    changes.setdefault(start, {})["started"] = _notice_ref(checks[start])
                if end is not None:
                    changes.setdefault(end, {})["ended"] = _notice_ref(checks[last])
            for index, change in changes.items():
                row = rows[index]
                events.append(dict(check_id=row["id"], plan_id=plan_id, decision_id=row["decision_id"],
                                   asset_id=row["asset"], recorded_at=row["recorded_at"], **change))
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise HTTPException(409, "模拟检查归档异常，请核对检查历史") from exc
    events.sort(key=lambda event: event["check_id"])
    return dict(simulation_only=True, historical=True, after=after, cursor=cursor,
                through=through, has_more=cursor < through, events=events)


def _notice_ref(check):
    check_id, status, code, reason = check
    return dict(check_id=check_id, status=status, code=code, reason=reason)
