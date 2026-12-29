"""Reprice pending and proposed reservations against one local close panel."""
import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256

import exchange_calendars as xcals

from api.services.portfolio_performance import _amount, _negative
from data import company_prices
from data.cache import default_db_path
from utils.market_calendar import latest_close


def _measure(core, capital, amounts, marks, dates, symbol, cap):
    if not amounts:
        return None
    names = sorted(amounts)
    missing = [s for s in names if any((s, d) not in marks for d in dates)]
    if missing:
        raise ValueError("缺少连续收盘价 · " + "、".join(missing))
    prices = [[marks[s, d]["close"] for d in dates] for s in names]
    index = names.index(symbol) if symbol in names else None
    volatility, headroom, contribution, exceeded = core.candidate_risk(
        capital, [amounts[s] for s in names], prices, len(dates)-1, index, cap)
    return dict(volatility=volatility, headroom=headroom, contribution=contribution, exceeded=exceeded)


def compare(value, report, pending, proposal, currencies, cap):
    symbol = proposal["symbol"] if proposal else None
    issues = []
    result = dict(symbol=symbol, cap=cap, windows=[], issues=issues)
    if value["base"] != "USD" or any(
            line["eligible"] and (line["currency"] != "USD" or line["kind"] == "investment")
            for line in value["lines"]) or any(
            currencies.get(p["symbol"]) != "USD" for p in pending + ([proposal] if proposal else [])):
        issues.append("动态风险仅覆盖美元直接持仓和美元计划，无法覆盖账外投资或未知币种")
        return result
    try:
        import pios_core as core
        if core.API_VERSION != 1 or not callable(getattr(core, "candidate_risk", None)):
            raise ImportError
        if proposal:
            loss, cash = report["limits"][0], report["limits"][-1]
            result["balances"] = [
                dict(net_cash=core.sum_amounts([_amount(value["liquidity"]), _negative(value["debt"]),
                                                _negative(cash["pending"]), _negative(cash["change"]) if added else "0"]),
                     stress=core.sum_amounts([_amount(loss["current"]), _amount(loss["pending"]),
                                              _amount(loss["change"]) if added else "0"]),
                     remaining=core.sum_amounts([_amount(loss["left"]), "0" if added else _amount(loss["change"])]),
                     available=core.sum_amounts([_amount(cash["left"]), "0" if added else _amount(cash["change"])]))
                for added in (False, True)
            ]
        parts = defaultdict(list)
        for name, row in report["positions"].items():
            if row["invested"] > 0:
                parts[name].append(_amount(row["invested"]))
        for plan in pending:
            parts[plan["symbol"]].append(plan["amount"])
        before = {s: core.sum_amounts(v) for s, v in parts.items()}
        after = before.copy()
        if proposal:
            after[symbol] = core.sum_amounts([before.get(symbol, "0"), proposal["amount"]])
        if not after:
            return result
        capital = _amount(report["investable"])
        cutoff = min(value["day"], latest_close(datetime.now(timezone.utc)).isoformat())
        sessions = xcals.get_calendar("XNYS").schedule.loc[:cutoff].tail(61)
        days = [stamp.date().isoformat() for stamp in sessions.index]
        if len(days) != 61:
            raise ValueError("交易日历覆盖不足")
        names = sorted(after)
        marks = company_prices.marks_for_symbols(default_db_path(), names, set(days))
        panel = [[s, d, marks.get((s, d))] for s in names for d in days]
        result.update(end=days[-1], engine=core.__version__, before=before, after=after,
                      sources=sorted({m["source"] for m in marks.values()}),
                      price_revision=sha256(json.dumps(panel, sort_keys=True).encode()).hexdigest())
        for size in (20, 60):
            dates = days[-(size+1):]
            complete = [all((s, d) in marks for s in names) for d in dates]
            samples = sum(a and b for a, b in zip(complete, complete[1:]))
            row = dict(window=size, start=dates[0], samples=samples, before=None, after=None)
            result["windows"].append(row)
            for key, amounts in [("before", before), ("after", after)] if proposal else [("after", after)]:
                try:
                    row[key] = _measure(core, capital, amounts, marks, dates, symbol, cap)
                except (ValueError, OverflowError) as exc:
                    message = f"{size} 日 · {exc}"
                    if message not in issues:
                        issues.append(message)
            if row["after"] and row["after"]["exceeded"]:
                issues.append(f"{size} 日年化波动率超过 {cap}% 上限")
    except (ImportError, AttributeError, OSError):
        issues.append("候选风险需要 pios_core 0.25.0 或更新版本")
    except sqlite3.Error:
        issues.append("本机行情缓存无法读取")
    except (ArithmeticError, ValueError) as exc:
        issues.append(f"动态风险无法计算 · {exc}")
    return result
