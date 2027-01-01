"""One daily market-red notification per XNYS session and destination."""
from contextlib import closing
import json
import sqlite3


def _connect(path):
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _latest(db, destination, day):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='risk_delivery'").fetchone():
        return None
    row = db.execute("""SELECT id, status, started_at FROM risk_delivery
                        WHERE destination=? AND day=? ORDER BY id DESC LIMIT 1""",
                     (destination, day)).fetchone()
    return dict(row) if row else None


def status(path, destination, day):
    with closing(_connect(path)) as db:
        return _latest(db, destination, day)


def prepare(path, destination, day, *, reserve=False, expected=None):
    """Re-read the archived light and prior attempt atomically before sending."""
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE" if reserve else "BEGIN")
        previous = _latest(db, destination, day)
        if previous and previous["status"] != "not_delivered":
            return previous
        if reserve and previous != expected:
            return dict(status="changed")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='market_state_history'").fetchone():
            return dict(status="missing")
        row = db.execute("SELECT payload FROM market_state_history WHERE scan_date=?", (day,)).fetchone()
        if not row:
            return dict(status="missing")
        market = json.loads(row[0])
        if market["target_date"] != day or market["level"] != "red":
            return dict(status="inactive")
        if not reserve:
            return dict(status="ready", previous=previous)
        db.execute("""CREATE TABLE IF NOT EXISTS risk_delivery (
            id INTEGER PRIMARY KEY, destination TEXT NOT NULL, day TEXT NOT NULL,
            started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            status TEXT NOT NULL DEFAULT 'unknown' CHECK(status IN ('unknown','delivered','not_delivered')),
            evidence TEXT, resolved_at TEXT, UNIQUE(destination,evidence))""")
        attempt = db.execute("INSERT INTO risk_delivery(destination,day) VALUES (?,?)",
                             (destination, day)).lastrowid
        return dict(status="reserved", id=attempt)


def resolve(path, destination, day, attempt, result, evidence):
    if result not in ("delivered", "not_delivered") or not evidence.strip() or not evidence.isprintable():
        raise ValueError("请提供核实后的状态与回执依据")
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = _latest(db, destination, day)
        if not current or current["id"] != attempt or current["status"] != "unknown":
            raise ValueError("请核实窗口、日期和待确认的尝试编号")
        db.execute("""UPDATE risk_delivery SET status=?, evidence=?, resolved_at=CURRENT_TIMESTAMP
                      WHERE id=?""", (result, evidence.strip(), attempt))
