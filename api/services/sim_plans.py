"""Manual long scenarios. Checks only record the result and return an on-screen alert."""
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


def _snapshot(db, source, body):
    ctx = decisions._context(db, source, body.asset_id, body.horizon, latest_only=True)
    capital, reservation = decisions.current_budget(ctx, body)
    scope = json.loads(ledger.wealth_version(db)["plan"])["scope"]
    if scope.get(body.account_id) != "invest":
        raise HTTPException(409, "请选择当前估值中的投资账户")
    decision = ctx["history"][0]["snapshot"]
    sizing = position_size.calculate(body, capital, reservation)
    _in_band(body, body.entry)
    return dict(terms=body.model_dump(mode="json"), sizing=sizing, direction="long",
                simulation_only=True, symbol=ctx["symbol"], expires=decision["action"]["expires"],
                valuation_day=ctx["valuation_day"], reservation_id=reservation["id"],
                budget_version=ctx["budget_version"], wealth_version=ctx["wealth_version"])


def preview(path, source, body):
    with ledger.transaction(path) as db:
        snapshot = _snapshot(db, source, body)
    token = local_actions.remember(("sim_plan", path, source), snapshot)
    return dict(token=token, **snapshot)


def confirm(path, source, token):
    saved = local_actions.consume(("sim_plan", path, source), token)
    with decisions.guarded_write(path, source) as db:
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
            if _snapshot(db, source, terms) != saved:
                raise HTTPException(409, "计划依据或仓位已变化")
            if (price_time.date() != now.date() or price_time < datetime.fromisoformat(rows[0]["recorded_at"])
                    or not timedelta(0) <= now - price_time <= timedelta(minutes=15)):
                raise HTTPException(409, "须提供计划建立后、当日且最近 15 分钟内的报价")
            hit = _in_band(terms, observation.price)
            result.update(status="alert" if hit else "waiting",
                          reason="已进入计划区间，仅提醒" if hit else "未进入计划区间")
        except HTTPException as exc:
            result.update(status="blocked", reason=exc.detail, code=exc.status_code)
        stamp = now.isoformat()
        key = ledger.save_sim_check(db, plan_id, result, stamp)
    return dict(id=key, plan_id=plan_id, recorded_at=stamp, **result)
