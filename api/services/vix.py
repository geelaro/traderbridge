"""Owner-only countercyclical research. No reservations, orders or ledger writes."""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
import sqlite3

import exchange_calendars as xcals
from fastapi import HTTPException

from api.services import budget
from api.services.portfolio_performance import _amount, _negative
from data import account_ledger as ledger, company_prices, vix_history
from utils.market_calendar import latest_close

RULE = "vix-close-20-16-v1"


def _core():
    try:
        import pios_core as core
        if core.API_VERSION == 1 and callable(core.vix_market) and callable(core.vix_simulation):
            return core
    except (ImportError, AttributeError, OSError):
        pass
    raise HTTPException(503, "VIX 研究需要 pios_core 0.26.0 或更新版本")


def _market(cache, now):
    end = latest_close(now).isoformat()
    sessions = xcals.get_calendar("XNYS").schedule.loc[:end]
    days = [s.date().isoformat() for s in sessions.index]
    marks = company_prices.marks_for_symbols(cache, ["^VIX", "SPY"], set(days))
    archive = vix_history.read(cache, days[0], end, now.isoformat())
    first = next((i for i, d in enumerate(days) if ("SPY", d) in marks), len(days))
    days = days[min(first, max(0, len(days)-1260)):]
    vix = [archive.get(d) or marks.get(("^VIX", d)) or {} for d in days]
    spy = [marks.get(("SPY", d), {}) for d in days]
    stages, changes, ranks, ma, drawdown = _core().vix_market(
        [m.get("close") for m in vix], [m.get("close") for m in spy])
    issues = []
    if not all(vix[-2:]):
        issues.append("缺少相邻交易日 VIX 收盘，暂停穿越判断")
    if not all(spy[-200:]):
        issues.append("SPY 收盘不完整，趋势待核实")
    peak_start = days[0]
    peak_gaps = sum(not m for m in spy)
    recent_drawdown = None
    if all(spy[-1260:]) and len(spy) >= 1260:
        recent_drawdown = _core().vix_market(
            [m.get("close") for m in vix[-1260:]], [m.get("close") for m in spy[-1260:]])[-1]
    if peak_gaps:
        drawdown = None

    def coverage(series):
        return dict(count=sum(bool(m) for m in series),
                    latest=next((d for d, m in reversed(list(zip(days, series))) if m), None),
                    sources=sorted({m["source"] for m in series if m}),
                    gaps=[d for d, m in zip(days, series) if not m])
    days, vix, spy = days[-1260:], vix[-1260:], spy[-1260:]
    return dict(day=end, previous_day=days[-2], start=days[0], sessions=len(days), peak_start=peak_start,
                previous=vix[-2], current=vix[-1], stages=list(stages), changes=changes, ranks=ranks,
                ma=ma, drawdown=drawdown, peak_gaps=peak_gaps, recent_drawdown=recent_drawdown, vix=coverage(vix), spy=coverage(spy),
                issues=issues, rule=RULE, event=f"portfolio:{end}:{RULE}" if stages else None)


def _portfolio(path):
    if not path.exists():
        return dict(issues=["尚未登记账户"], positions=[], accounts=[])
    with ledger.transaction(path) as db:
        state = budget._state(db)
        accounts = ledger.accounts(db)
        saved = ledger.wealth_version(db)
    report = state["report"]
    issues = list(report["issues"])
    result = dict(issues=issues, accounts=[], positions=[], budget=state["version"],
                  wealth=state["wealth_version"], limits=report["limits"])
    if not saved or not report["limits"]:
        return result
    value = json.loads(saved["snapshot"])["result"]
    lines = [r for r in value["lines"] if r["eligible"]]
    if value["base"] != "USD" or any(r["currency"] != "USD" or r["kind"] == "investment" for r in lines):
        issues.append("模拟仅支持美元直接持仓")
        return result
    core = _core()

    def total(rows, kind):
        return core.sum_amounts([_amount(r["value"]) for r in rows if r["kind"] == kind] or ["0"])

    for account in accounts:
        rows = [r for r in lines if r.get("account_id") == account["id"]]
        if not rows:
            continue
        loan = total(rows, "debt")
        result["accounts"].append(dict(id=account["id"], alias=account["alias"],
                                       cash=total(rows, "cash"), debt=loan))
        for row in rows:
            if row["kind"] != "security":
                continue
            tags = state["rules"]["positions"][row["name"]]
            if tags["bucket"] == "active":
                result["positions"].append(dict(account=account["id"], alias=account["alias"],
                    symbol=row["name"], value=_amount(row["value"]), stress=tags["stress"], loan=loan))
    loss, cash = report["limits"][0], report["limits"][-1]
    result.update(capital=_amount(value["investable"]), exposure=total(lines, "security"),
                  debt=_amount(value["debt"]), cash=_amount(value["liquidity"]),
                  pending=_amount(cash["pending"]), loss=core.sum_amounts([_amount(loss["current"]), _amount(loss["pending"])]))
    return result


def overview(path, cache):
    try:
        market = _market(cache, datetime.now(timezone.utc))
    except (sqlite3.Error, ValueError, ArithmeticError):
        market = dict(issues=["行情不可用，暂停穿越判断"], stages=[], event=None)
    portfolio = _portfolio(path)
    revision = sha256(json.dumps([market, portfolio], sort_keys=True).encode()).hexdigest()
    return dict(market=market, portfolio=portfolio, revision=revision)


def simulate(path, cache, body):
    state = overview(path, cache)
    if state["revision"] != body.revision:
        raise HTTPException(409, "行情或组合已变化，请刷新")
    p = state["portfolio"]
    if p["issues"] or state["market"]["issues"]:
        raise HTTPException(409, "请先核对行情、财富估值及风险预算")
    target = next((r for r in p["positions"] if (r["account"], r["symbol"]) == (body.account, body.symbol)), None)
    if not target or set(body.frozen) != {a["id"] for a in p["accounts"]}:
        raise HTTPException(409, "请核对主动仓和全部账户冻结金额")
    core = _core()
    try:
        if set(body.assigned) != set(body.frozen) or core.sum_amounts(
                [_amount(v) for v in body.assigned.values()]) != _amount(p["pending"]):
            raise ValueError("各账户在途分配之和必须与预算在途金额一致")
        for a in p["accounts"]:
            key = a["id"]
            free = core.sum_amounts([a["cash"], _negative(body.frozen[key]),
                                     _negative(body.assigned[key])])
            if Decimal(free) < 0:
                raise ValueError(a["alias"] + " 现金不足以覆盖冻结与在途占用")
        frozen = core.sum_amounts([_amount(v) for v in body.frozen.values()])
        fields = [p[k] for k in ("capital", "exposure", "debt", "cash", "pending")]
        fields.extend([frozen, p["loss"], target["value"], target["loan"], _amount(body.sale), _amount(body.cost)])
        rows = core.vix_simulation(fields, target["stress"])
    except (ArithmeticError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return dict(rows=rows, event=state["market"]["event"], reason=body.reason, inputs=body.model_dump(mode="json"))
