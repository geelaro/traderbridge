"""Read-only attribution from archived and confirmed investment-account marks and matched ledger rows."""
from bisect import bisect_right
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from importlib import import_module
import json
import sqlite3

from fastapi import HTTPException

from api.services.wealth import ledger_digest
from data import account_ledger as ledger, company_prices, funds, holdings, wealth_archive
from utils.sectors import get_sector


def _amount(value):
    with localcontext() as ctx:
        ctx.prec = 72
        return format(Decimal(value).quantize(Decimal(".000001"), rounding=ROUND_HALF_UP), "f")


def _negative(value):
    return _amount(Decimal(value).copy_negate())


def _read(path, start, end):
    snapshots = {}
    if not path.exists():
        return snapshots, [], [], []
    with ledger.transaction(path) as db:
        if ledger.wealth_version(db):
            for row in db.execute("SELECT * FROM pios_wealth ORDER BY id"):
                plan = json.loads(row["plan"])
                day = plan["day"]
                if (not start or day >= start.isoformat()) and (not end or day <= end.isoformat()):
                    snapshots[day] = dict(version=row["id"], plan=plan, **json.loads(row["snapshot"]))
        accounts = ledger.accounts(db)
        automatic = wealth_archive.history(path, start, end, accounts)
        for day, snapshot in automatic.items():
            if day not in snapshots or snapshots[day]["result"]["issues"]:
                snapshots[day] = snapshot
        trades = []
        for rows in ledger.all_histories(db, accounts).values():
            holdings.balances(rows)  # restores the realized amounts present in the saved digest
            trades.extend(rows)
        return snapshots, accounts, trades, ledger.fund_rows(db)


def _validate(snapshots, accounts, trades, movements, scope, base):
    # The same account history applies until the next trade or cash event.
    # Include cancelled rows: retroactive edits must still invalidate snapshots.
    change_days = sorted({r["day"] for r in trades} | {r["day"] for r in movements})
    digests = {}
    for day, snap in snapshots.items():
        plan = snap["plan"]
        if not scope or scope != {k for k, use in plan["scope"].items() if use == "invest"} or base != plan["base"]:
            return f"{day} 投资账户范围或币种不一致，请缩小日期区间"
        if snap["result"]["issues"]:
            return f"{day} 估值未完成，请核对财富战略"
        historical = snap["accounts"]
        owners = frozenset(r["id"] for r in historical)
        if [a for a in accounts if a["id"] in owners] != historical:
            return f"{day} 未能核对历史流水，可能存在补录或撤销，请重新核对区间"
        key = owners, bisect_right(change_days, day)
        if key not in digests:
            rows = [r for r in trades if r["account_id"] in owners and r["day"] <= day]
            cash = [r for r in movements if r["account_id"] in owners and r["day"] <= day]
            digests[key] = ledger_digest(historical, rows, cash)
        if digests[key] != snap.get("ledger_revision"):
            return f"{day} 未能核对历史流水，可能存在补录或撤销，请重新核对区间"


def _attribution(core, report, marks, days, events, trades, nav, base):
    if any(e["currency"] != base for e in events if e["kind"] in ("buy", "sell", "fee", "dividend")):
        return None
    components, sectors = defaultdict(list), defaultdict(list)
    for day, direction in ((days[0], _negative), (days[-1], _amount)):
        for line in marks[day]:
            if line["kind"] == "security":
                components[line["name"]].append(direction(line["value"]))
    fees, sales, volumes, dividends = [], [], [], []
    for event in events:
        kind = event["kind"]
        if kind == "fee":
            fees.append(_negative(event["amount"]))
        elif kind == "dividend":
            dividends.append(_amount(event["amount"]))
        elif kind in ("buy", "sell"):
            row = trades[event["id"]]
            fees.append(_amount(row["fee"]))
            cash = _amount(event["amount"])
            components[row["symbol"]].append(cash)
            gross = core.sum_amounts([cash, fees[-1]])
            volumes.append(gross if kind == "sell" else _negative(gross))
            if kind == "sell":
                sales.append(_amount(row["realized"]))
    stocks = {s: core.sum_amounts(v) for s, v in components.items()}
    for symbol, value in stocks.items():
        sectors[get_sector(symbol)].append(value)
    stats = core.return_attribution(report["profit"], list(stocks.values()), fees, sales, volumes, list(nav.values()))
    return dict(**stats, dividends=core.sum_amounts(dividends), stocks=stocks,
                sectors={s: core.sum_amounts(v) for s, v in sectors.items()})


def report(path, cache, benchmark, start=None, end=None):
    if start and end and start >= end:
        raise HTTPException(422, "结束日期必须晚于开始日期")
    snapshots, accounts, trades, movements = _read(path, start, end)
    days = sorted(snapshots)
    result = dict(symbol=benchmark, issues=[], points=[], metrics=None, attribution=None, dates=days)
    issues = result["issues"]
    if len(days) < 2:
        issues.append("收益曲线需至少两个日期的完整估值，可等待每日自动归档或手动确认估值")
        return result
    first = snapshots[days[0]]["plan"]
    base = result["base"] = first["base"]
    scope = {k for k, use in first["scope"].items() if use == "invest"}
    issue = _validate(snapshots, accounts, trades, movements, scope, base)
    if issue:
        issues.append(issue)
        return result
    replay = funds.replay([a["id"] for a in accounts], movements, trades)
    events = [e for e in replay["history"] if e["account_id"] in scope and days[0] < e["day"] <= days[-1]]
    if any(e["kind"] == "opening" for e in events) or any(
            t["account_id"] in scope and not t["cancelled"] and t["kind"] == "opening"
            and days[0] < t["day"] <= days[-1] for t in trades):
        issues.append("区间内新增期初余额，请从期初登记完成后开始计算")
        return result
    external = defaultdict(list)
    for e in events:
        if e["kind"] in ("deposit", "withdrawal") or (e["kind"] == "transfer" and e["peer"] not in scope):
            if e["currency"] != base:
                issues.append(f"{e['day']} 外部现金流缺少已核实的本币换算")
                return result
            external[e["day"]].append(_amount(e["amount"]))
    marks = {d: [r for r in snapshots[d]["result"]["lines"] if r["account_id"] in scope] for d in days}
    prices = {}
    if base == "USD":
        try:
            prices = company_prices.marks(cache, benchmark, benchmark, set(days))
        except sqlite3.Error:
            issues.append("行情缓存不可用")
        if len(prices) != len(days):
            issues.append("基准缺少部分估值日收盘价，缺口不补价")
    else:
        issues.append("美元基准与估值币种不同，暂停比较")
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1:
            raise RuntimeError("incompatible API")
        nav = {d: core.sum_amounts([(_negative if r["kind"] == "debt" else _amount)(r["value"])
                                    for r in marks[d]]) for d in days}
        flows = {day: core.sum_amounts(legs) for day, legs in external.items()}
        dates = sorted(set(days) | {d for d, v in flows.items() if Decimal(v)})
        rows = [(date.fromisoformat(d).toordinal(), nav.get(d), flows.get(d, "0"),
                 prices.get((benchmark, d), {}).get("close")) for d in dates]
        metrics = core.portfolio_returns(rows)
        points = [dict(day=d, nav=nav.get(d), flow=flows.get(d, "0"), version=snapshots.get(d, {}).get("version"),
                       twr=t, benchmark=b, mark=prices.get((benchmark, d)))
                  for d, (_, t, b) in zip(dates, metrics.pop("curve"), strict=True)]
        attribution = _attribution(core, metrics, marks, days, events, {t["id"]: t for t in trades}, nav, base)
    except ValueError as exc:
        issues.append(str(exc))
        return result
    except (ImportError, OSError, AttributeError, RuntimeError, TypeError, KeyError, ArithmeticError) as exc:
        raise HTTPException(503, "组合绩效需要兼容的 pios_core 0.9.0 扩展") from exc
    if attribution is None:
        issues.append("交易或费用涉及外币，缺少成交日汇率，暂停交易归因")
    if metrics["twr"] is None:
        missing = "、".join(d for d in dates if d not in nav)
        issues.append(f"{missing} 缺少现金流日估值，无法计算完整时间加权收益" if missing else "净值无法连续复利")
    if metrics["annual_mwr"] is None:
        issues.append("未找到满足资金余额约束的年化收益率")
    if metrics["volatility"] is None:
        issues.append("波动率和夏普比率需要至少三次等间隔且连续可比的估值")
    return dict(result, metrics=metrics, points=points, attribution=attribution)
