"""Receipt-aware collection and read-only coverage for prospective monitoring."""
import json
import os
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from data import pit_archive as pit
from data import pios_validation_runs as runs, pios_validation_snapshot as snap

FIRST = "2026-12-31"  # previous close for the first post-freeze trading session
MINUTE = 60_000_000
CHECK_SECONDS = 15 * 60


def calendar(at):
    days = pit.grid((at - timedelta(days=15)).date(), at.date())
    return {day: bounds for day, bounds in days.items()
            if day >= FIRST and bounds[0] < pit.micros(at)}


def collect_due(*, manual=False, allowed=lambda: True):
    """One attempt per missing symbol per slot. Recover scheduling state from receipts."""
    with pit.collector_lock():
        at = pit.now()
        days = calendar(at)
        if not days:
            return {}
        day = max(days)
        close, deadline = days[day]
        slots = (close + 30*MINUTE, close + 120*MINUTE, deadline - 60*MINUTE)
        due = [s for s in slots if s <= pit.micros(at) < deadline]
        if pit.micros(at) >= deadline or (not manual and not due):
            return {}
        view = pit.report(day, day, at)
        attempted = {e["symbol"] for e in view["attempts"]
                     if pit.micros(pit.utc(e["started_at"])) >= (
                         pit.micros(at) - MINUTE if manual else max(due))}
        result = {}
        for symbol in pit.FEEDS:
            if (not view["coverage"][day][symbol] and symbol not in attempted
                    and pit.micros(pit.now()) < deadline and allowed()):
                result[symbol] = pit.capture(symbol, day)
        return result


def coverage(at):
    days = calendar(at)
    if not days:
        return {}, []
    last = max(days)
    view = pit.report(FIRST, last, at)
    return view["coverage"], view["attempts"]


def summary(rows, attempts):
    if not rows:
        return dict(session=None, expected=0, complete=0, pairs=0, gaps=[], feeds={})
    day = max(rows)
    gaps = [d for d, r in rows.items() if not all(r[s] for s in pit.FEEDS)]
    feeds = {}
    for symbol in pit.FEEDS:
        last = next((e for e in reversed(attempts) if e["symbol"] == symbol and e["session_date"] == day), None)
        state = rows[day]["status"][symbol]
        if last and last["status"] != "OBSERVED" and not rows[day][symbol]:
            state = last["status"]
        feeds[symbol] = state
    return dict(session=day, expected=len(rows), complete=len(rows)-len(gaps),
                pairs=sum(r["adjacent_complete"] for r in rows.values()), gaps=gaps[-10:], feeds=feeds)


def check(ok):
    if not ok:
        raise ValueError("invalid research checkpoint")


def research_target():
    snap.protocol()
    folder = Path(os.getenv("TRADERBRIDGE_R18_RUN", "review/final"))
    check(not folder.anchor and folder.parts and ".." not in folder.parts)
    db = runs.checked(snap.BASE / folder / "r18.db")
    with runs.connection(db) as conn:
        (key,), = conn.execute("SELECT id FROM run LIMIT 2").fetchall()
        meta = runs.identity(conn, key)
        check(meta["protocol"] == snap.HASH and meta["rules"] == snap.RULES and meta["level"] == "L1")
    return db, key


def checkpoint(collect, monitor=None, *, manual=False, allowed=lambda: True, run_id=None):
    db, key = research_target()
    check(run_id is None or run_id == key)
    snap.safe(db.parent / "watch.lock")
    with runs.writer(snap.safe(db.parent / "watch")):
        target = snap.safe(db.parent / "watch.json")
        prior = json.loads(target.read_bytes(), object_pairs_hook=snap.unique) if target.exists() else None
        if prior:
            check(prior["run_id"] == key and pit.utc(prior["checked_at"]) <= pit.now())
        capture = collect_due(manual=manual, allowed=allowed) if collect else {}
        at = pit.now()
        rows, attempts = coverage(at)
        # Preserve the previous checkpoint if a valid-looking archive lost its tail.
        if prior and prior["head"]:
            check(any(event["receipt"] == prior["head"] for event in attempts))
        report = summary(rows, attempts)
        state = prior.get("monitor", "OFF") if prior and monitor is None else "OFF"
        if monitor:
            try:
                state = monitor(db, key, rows, attempts, at)
            except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, IndexError, RuntimeError):
                state = "INPUT_BLOCKED"
        report.update(run_id=key, checked_at=at.isoformat(), monitor=state, collecting=collect,
                      head=attempts[-1]["receipt"] if attempts else None)
        temp = snap.safe(db.parent / ("watch-"+uuid4().hex+".tmp"))
        pit.durable(temp, snap.encode(report))
        temp.replace(target)
        return dict(report, capture=capture)
