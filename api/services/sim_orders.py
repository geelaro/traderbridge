"""Append-only manual simulation. Never touch broker, cash or live reservation records."""
from datetime import date, datetime, timedelta
from importlib import import_module
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from api.schemas.briefings import SGT
from api.schemas.sim_plans import Terms
from api.services import decisions, local_actions, sim_plans
from api.services.native_amounts import Amount
from api.services.native_core import require_core
from data import account_ledger as ledger
from data.asset_catalog import directory
from utils.env import load_toml


class Report(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    status: Literal["open", "partial", "filled", "cancelled"]
    filled: int = Field(ge=0)
    remaining: int = Field(ge=0)
    cancelled: int = Field(ge=0)
    unique_events: int = Field(ge=0)
    outside_band: list[str]
    over_budget: bool
    gross: Amount
    fees: Amount
    spent: Amount
    reserved: Amount
    released: Amount


def _replay(plan, events):
    terms = plan["terms"]
    receipts = [(e["ref"], e["kind"], e.get("quantity"), e.get("price"), e.get("fee")) for e in events]
    try:
        core = require_core("replay_long_order", loader=import_module)
        try:
            result = core.replay_long_order(quantity=plan["sizing"]["quantity"], lower=terms["lower"],
                                            entry=terms["entry"], cost=terms["cost"], receipts=receipts)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        report = Report.model_validate(result)
        if (report.unique_events != len(receipts)
                or report.filled + report.remaining + report.cancelled != plan["sizing"]["quantity"]):
            raise RuntimeError("inconsistent replay")
        return report.model_dump()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "模拟订单需要兼容的 pios_core 0.3.0 或更新版本") from exc


class Execution(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    held: int = Field(ge=0)
    proceeds: Amount
    sell_fees: Amount
    price_delta: str = Field(pattern=r"^-?[0-9]{1,20}\.[0-9]{6}$")
    fee_delta: str = Field(pattern=r"^-?[0-9]{1,20}\.[0-9]{6}$")


def _execution(plan, report, receipts, opened):
    trades = [e for e in receipts if "executed_at" in e]
    sales = [(e["quantity"], e["price"], e["fee"]) for e in trades if e["kind"] == "reduce"]
    terms = plan["terms"]
    try:
        core = require_core("execution_delta", loader=import_module)
        try:
            result = core.execution_delta(terms["entry"], terms["cost"], report["filled"],
                                          report["gross"], report["fees"], sales)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        delta = Execution.model_validate(result)
        if delta.held + sum(q for q, _, _ in sales) != report["filled"]:
            raise RuntimeError("invalid quantity")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "成交偏差需要 pios_core 0.8.0 或更新版本") from exc
    elapsed = datetime.fromisoformat(trades[-1]["executed_at"]) - datetime.fromisoformat(opened)
    return dict(**delta.model_dump(), elapsed_seconds=int(elapsed.total_seconds()),
                quantity_gap=report["remaining"] + report["cancelled"])


def _symbols():
    return sorted(s for s, a in directory(load_toml(local_actions.WATCHLIST), date.today()).items()
                  if a["eligible"] and a["currency"] == "USD")


def overview(path):
    if not path.exists():
        return dict(accounts=[], symbols=[], orders=[], unmatched=[])
    with ledger.transaction(path) as db:
        accounts = ledger.accounts(db)
        plans = {p["id"]: p for p in ledger.sim_plans(db)}
        events = ledger.sim_events(db)
    groups, unmatched = {}, []
    for row in events:
        if row["plan_id"] is None:
            unmatched.append(row)
        else:
            groups.setdefault(row["plan_id"], []).append(row)
    return dict(accounts=accounts, symbols=_symbols(), unmatched=unmatched[::-1],
                orders=[dict(plan=plans[k], events=v) for k, v in reversed(groups.items())])


def _open(db, source, plan_id, snap, now):
    current, _ = sim_plans.evaluate_plan(db, source, Terms.model_validate(snap["terms"]), plan_id)
    if current != snap:
        raise HTTPException(409, "计划依据已变化")
    checks = ledger.sim_checks(db, plan_id, latest_only=True)
    if not checks or checks[0]["snapshot"]["status"] != "alert":
        raise HTTPException(409, "请先完成一次入场区间内的报价检查")
    latest = checks[0]
    obs = latest["snapshot"]["observation"]
    stamp = datetime.fromisoformat(obs["observed_at"]).astimezone(SGT)
    if stamp.date() != now.date() or not timedelta(0) <= now-stamp <= timedelta(minutes=15):
        raise HTTPException(409, "报价已过期，请重新检查")
    return latest["id"]


def _review(db, source, item):
    now = datetime.now(SGT)
    event = dict(item)
    plan_id = event.get("plan_id")
    if plan_id:
        plans = ledger.sim_plans(db, plan_id)
        if not plans:
            raise HTTPException(404, "未找到模拟计划")
        plan = plans[0]["snapshot"]
        event["account_id"] = plans[0]["account_id"]
    prior = ledger.sim_events(db, key=(event["account_id"], event["ref"]))
    if prior:
        if prior[0]["snapshot"]["event"] != event:
            raise HTTPException(409, "该账户已使用此编号，请核对原回执")
        return dict(duplicate=prior[0]["id"], **prior[0]["snapshot"])
    if "executed_at" in event:
        executed = datetime.fromisoformat(event["executed_at"])
        if executed > now:
            raise HTTPException(422, "成交时间不能晚于当前时间")
    if not plan_id:
        if event["account_id"] not in {a["id"] for a in ledger.accounts(db)} or event["symbol"] not in _symbols():
            raise HTTPException(409, "请选择已登记账户及观察列表中的美元标的")
        return dict(event=event, symbol=event["symbol"], report=None, previous=0, simulation_only=True)

    rows = ledger.sim_events(db, plan_id=plan_id)
    if event["kind"] == "open":
        if rows:
            raise HTTPException(409, "此计划已登记模拟委托")
        check_id = _open(db, source, plan_id, plan, now)
        receipts = []
    else:
        if not rows:
            raise HTTPException(409, "请先登记模拟委托")
        if event["kind"] == "fill" and executed < datetime.fromisoformat(rows[0]["recorded_at"]):
            raise HTTPException(422, "成交时间不能早于模拟委托")
        check_id = rows[0]["snapshot"]["check_id"]
        receipts = [r["snapshot"]["event"] for r in rows[1:]] + [event]
        if event["kind"] == "reduce":
            if rows[-1]["snapshot"]["report"]["remaining"]:
                raise HTTPException(409, "请先完成建仓或撤销剩余委托")
            if any(executed < datetime.fromisoformat(e["executed_at"]) for e in receipts if "executed_at" in e):
                raise HTTPException(422, "减仓不能早于此前成交")
    report = _replay(plan, [e for e in receipts if e["kind"] != "reduce"])
    extra = {}
    if report["filled"]:
        extra["execution"] = _execution(plan, report, receipts, rows[0]["recorded_at"])
    return dict(event=event, symbol=plan["symbol"], report=report, **extra,
                check_id=check_id, previous=rows[-1]["id"] if rows else 0, simulation_only=True)


def preview(path, source, body):
    item = body.model_dump(mode="json")
    if "executed_at" in item:
        item["executed_at"] = body.executed_at.astimezone(SGT).isoformat()
    with ledger.transaction(path) as db:
        result = _review(db, source, item)
    token = local_actions.remember(("sim_order", path, source), result)
    return dict(token=token, **result)


def confirm(path, source, token):
    saved = local_actions.consume(("sim_order", path, source), token)
    event = saved["event"]
    # A later withdrawal of approval cannot erase a past receipt or prevent cancellation.
    guard = (decisions.guarded_write(path, source) if event["kind"] == "open"
             else ledger.transaction(path, write=True))
    with guard as db:
        current = _review(db, source, event)
        if current.get("duplicate"):
            return dict(id=current["duplicate"], duplicate=True)
        if current != saved:
            raise HTTPException(409, "回执或计划已变化，请重新预览")
        key = ledger.append_sim_event(db, current, datetime.now(SGT).isoformat())
    return dict(id=key, duplicate=False)
