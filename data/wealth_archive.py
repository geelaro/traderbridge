"""Derived end-of-day valuations, isolated from manually confirmed ledger versions."""
from contextlib import closing
from datetime import date
from decimal import Decimal
import json
import re
import sqlite3

from data.funds import CURRENCIES

_SCHEMA = "CREATE TABLE IF NOT EXISTS valuations(day TEXT PRIMARY KEY, payload TEXT NOT NULL)"


def location(book):
    path = book.with_name(book.name + ".wealth-auto.db")
    if path.is_symlink():
        raise ValueError("估值归档路径不能是符号链接")
    return path


def record(book, snapshot):
    plan = snapshot["plan"]
    lines = [{k: row[k] for k in ("account_id", "kind", "name", "value")}
             for row in snapshot["result"]["lines"] if row["account_id"]]
    payload = dict(plan={k: plan[k] for k in ("base", "scope", "day", "prices", "rates")},
                   ledger_revision=snapshot["ledger_revision"], result=dict(lines=lines, issues=[]))
    with closing(sqlite3.connect(location(book))) as db, db:
        db.execute(_SCHEMA)
        return bool(db.execute("INSERT OR IGNORE INTO valuations VALUES (?,?)",
                               (plan["day"], json.dumps(payload))).rowcount)


def history(book, start, end, accounts):
    path = location(book)
    if not path.exists():
        return {}
    result = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        for day, payload in db.execute("SELECT day,payload FROM valuations WHERE day BETWEEN ? AND ?",
                                       (start.isoformat() if start else "", end.isoformat() if end else "9999-12-31")):
            entry = json.loads(payload)
            owners = entry["plan"]["scope"]
            entry["accounts"] = [a for a in accounts if a["id"] in owners]
            result[day] = entry
    return result


def _amount(value):
    if not isinstance(value, str):
        return False
    amount = Decimal(value)
    return amount.is_finite() and amount >= 0


def _check_entry(day, payload, owners):
    entry = json.loads(payload)
    plan, result = entry["plan"], entry["result"]
    scope = plan["scope"]
    if (date.fromisoformat(day).isoformat() != day or plan["day"] != day or plan["base"] not in CURRENCIES
            or not re.fullmatch(r"[0-9a-f]{64}", entry["ledger_revision"])
            or not isinstance(scope, dict) or not scope.keys() <= owners or "invest" not in scope.values()
            or any(use not in ("invest", "personal") for use in scope.values())
            or result["issues"] != [] or not isinstance(result["lines"], list)):
        raise ValueError("估值日期、资产范围或账本版本异常")
    for line in result["lines"]:
        if (line["account_id"] not in scope or line["kind"] not in ("cash", "debt", "security")
                or not isinstance(line["name"], str) or not line["name"] or not _amount(line["value"])):
            raise ValueError("估值明细异常")
    for group in ("prices", "rates"):
        if not isinstance(plan[group], dict):
            raise ValueError("估值行情格式异常")
        for mark in plan[group].values():
            if (mark["day"] != day or not _amount(mark["value"]) or not Decimal(mark["value"])
                    or not isinstance(mark["source"], str) or not mark["source"]):
                raise ValueError("估值行情异常")


def _checked_rows(db, owners):
    tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    if (tables != [("valuations",)] or db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
            or [r[1] for r in db.execute("PRAGMA table_info(valuations)")] != ["day", "payload"]):
        raise ValueError("估值归档结构异常")
    rows = []
    for day, payload in db.execute("SELECT day,payload FROM valuations ORDER BY day"):
        if rows and day == rows[-1][0]:
            raise ValueError("估值日期重复")
        _check_entry(day, payload, owners)
        rows.append([day, payload])
    if not rows:
        raise ValueError("暂无估值归档")
    return rows


def export_rows(book, owners):
    with closing(sqlite3.connect(location(book).absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        return _checked_rows(db, owners)


def restore_rows(path, owners, rows):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(_SCHEMA)
        db.executemany("INSERT INTO valuations VALUES (?,?)", rows)
        if _checked_rows(db, owners) != rows:
            raise ValueError("估值归档恢复不一致")
