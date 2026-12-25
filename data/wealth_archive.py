"""Derived end-of-day valuations, isolated from manually confirmed ledger versions."""
from contextlib import closing
import json
import sqlite3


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
        db.execute("CREATE TABLE IF NOT EXISTS valuations(day TEXT PRIMARY KEY, payload TEXT NOT NULL)")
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
