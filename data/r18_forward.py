"""Receipt-aware collection and read-only coverage for prospective monitoring."""
from datetime import timedelta

from data import pit_archive as pit

FIRST = "2026-12-31"  # previous close for the first post-freeze trading session
MINUTE = 60_000_000


def calendar(at):
    days = pit.grid((at - timedelta(days=15)).date(), at.date())
    return {day: bounds for day, bounds in days.items()
            if day >= FIRST and bounds[0] < pit.micros(at)}


def collect_due():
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
        if not due:
            return {}
        view = pit.report(day, day, at)
        attempted = {e["symbol"] for e in view["attempts"]
                     if pit.micros(pit.utc(e["started_at"])) >= max(due)}
        result = {}
        for symbol in pit.FEEDS:
            if (not view["coverage"][day][symbol] and symbol not in attempted
                    and pit.micros(pit.now()) < deadline):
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
