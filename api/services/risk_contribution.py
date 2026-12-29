"""Owner-only fixed-weight risk analysis for confirmed USD snapshots."""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from importlib import import_module
import json
import sqlite3

import exchange_calendars as xcals
from fastapi import HTTPException

from api.services import budget
from api.services.portfolio_performance import _amount
from data import account_ledger as ledger, company_prices
from utils.market_calendar import latest_close


def _window(core, capital, values, symbols, days, marks):
    size = len(days) - 1
    gaps = {s: [d for d in days if (s, d) not in marks] for s in symbols}
    complete = [all((s, d) in marks for s in symbols) for d in days]
    samples = sum(a and b for a, b in zip(complete, complete[1:]))
    result = dict(window=size, start=days[0], end=days[-1], samples=samples,
                  coverage=samples / size, missing={s: ds for s, ds in gaps.items() if ds},
                  metrics=None, issues=[])
    if samples != size:
        result["issues"].append("统一交易日收盘价不完整，暂停该窗口计算")
        return result
    prices = [[marks[s, d]["close"] for d in days] for s in symbols]
    try:
        result["metrics"] = core.risk_contribution(capital, values, prices, size)
    except (ValueError, OverflowError) as exc:
        result["issues"].append(str(exc))
    return result


def report(path, cache):
    if not path.exists():
        raise HTTPException(409, "请先登记账户并确认财富估值")
    with ledger.transaction(path) as db:
        state = budget._state(db)
        saved = ledger.wealth_version(db)
    if not saved:
        raise HTTPException(409, "请先确认财富估值")
    valuation = json.loads(saved["snapshot"])["result"]
    plan = json.loads(saved["plan"])
    account = state["report"]
    result = dict(wealth_version=state["wealth_version"], budget_version=state["version"],
                  day=valuation["day"], base=valuation["base"], investable=valuation["investable"],
                  liquidity=valuation["liquidity"], debt=valuation["debt"], pending=state["pending"],
                  budget_limits=account["limits"], budget_issues=account["issues"], issues=list(valuation["issues"]), windows=[],
                  scope="美元直接持仓，ETF 按基金本身计算，未穿透，仅供参考")
    issues = result["issues"]
    if account["investable"] is None or account["investable"] != valuation["investable"]:
        issues.append("请重新核对财富估值与当前账本、在途计划")
    if valuation["base"] != "USD" or any(
            line["eligible"] and (line["currency"] != "USD" or line["kind"] == "investment")
            for line in valuation["lines"]):
        issues.append("存在非美元敞口或账外投资，当前无法覆盖")
    if issues:
        return result
    positions = account["positions"]
    symbols = sorted(s for s, p in positions.items() if Decimal(p["invested"]) > 0)
    if not 1 <= len(symbols) <= 256 or Decimal(account["investable"]) <= 0:
        issues.append("需要正可投资净资产和 1 至 256 个可投资标的")
        return result
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not callable(getattr(core, "risk_contribution", None)):
            raise ImportError
    except (ImportError, AttributeError, OSError) as exc:
        raise HTTPException(503, "风险贡献需要 pios_core 0.23.0 或更新版本") from exc

    cutoff = min(valuation["day"], latest_close(datetime.now(timezone.utc)).isoformat())
    sessions = xcals.get_calendar("XNYS").schedule.loc[:cutoff].tail(61)
    if len(sessions) < 61:
        issues.append("估值日超出交易日历覆盖范围")
        return result
    days = [stamp.date().isoformat() for stamp in sessions.index]
    try:
        marks = company_prices.marks_for_symbols(cache, symbols, set(days))
    except sqlite3.Error as exc:
        raise HTTPException(503, "本机行情缓存无法读取") from exc
    values = [_amount(positions[s]["invested"]) for s in symbols]
    panel = [[s, d, marks.get((s, d))] for s in symbols for d in days]
    revision = sha256(json.dumps(panel, sort_keys=True).encode()).hexdigest()
    result.update(price_revision=revision, symbols=symbols, values=values, engine=core.__version__, sessions=days,
                  valuation_marks={s: plan["prices"][s] for s in symbols},
                  sources={s: [marks.get((s, d), {}).get("source") for d in days] for s in symbols})
    result["windows"] = [_window(core, _amount(account["investable"]), values, symbols,
                                 days[-(size+1):], marks) for size in (20, 60)]
    return result
