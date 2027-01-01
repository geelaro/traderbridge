"""Receipt-aware collection and read-only coverage for prospective monitoring."""
import json
import math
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


def collect_due(*, manual=False, allowed=lambda: True, required_receipt=None):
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
        # Check continuity under the collector lock before any network or archive write.
        view = pit.report(day, day, at, required_receipt=required_receipt)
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
        return dict(session=None, expected=0, complete=0, pairs=0, gaps=[], gap_details=[], feeds={})
    day = max(rows)
    gaps = sorted(d for d, r in rows.items() if not all(r[s] for s in pit.FEEDS))
    recent = gaps[-10:]
    wanted = set(recent) | {day}
    latest = {(e["session_date"], e["symbol"]): e for e in attempts if e["session_date"] in wanted}
    feeds = {}
    for symbol in pit.FEEDS:
        last = latest.get((day, symbol))
        state = rows[day]["status"][symbol]
        if last and last["status"] != "OBSERVED" and not rows[day][symbol]:
            state = last["status"]
        feeds[symbol] = state

    # Keep the PIT decision separate from transport failures. Only project
    # timestamps and status codes, never raw receipts or source URLs.
    details = []
    for session in recent:
        row = rows[session]
        missing = {}
        for symbol in pit.FEEDS:
            if row[symbol]:
                continue
            event = latest.get((session, symbol))
            missing[symbol] = dict(status=row["status"][symbol],
                                   last_status=event["status"] if event else None,
                                   last_attempt=event["started_at"] if event else None)
        details.append(dict(day=session, deadline=row["deadline"], missing=missing))
    return dict(session=day, expected=len(rows), complete=len(rows)-len(gaps),
                pairs=sum(r["adjacent_complete"] for r in rows.values()), gaps=recent,
                gap_details=details, feeds=feeds)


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
        anchor = prior["head"] if prior else None
        capture = collect_due(manual=manual, allowed=allowed, required_receipt=anchor) if collect else {}
        at = pit.now()
        rows, attempts = coverage(at)
        # Preserve the previous checkpoint if a valid-looking archive lost its tail.
        if anchor is not None:
            check(any(event["receipt"] == anchor for event in attempts))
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


def observations(request, key, coverage, attempts, at):
    check(request["run_id"] == key and request["synthetic"] is False and request["side"] in ("U", "L"))
    check(set(request) <= {"run_id", "synthetic", "side", "rows", "risk", "falsified"})
    check(all(type(request.get(k, False)) is bool for k in ("risk", "falsified")))
    rows = request["rows"]
    check(isinstance(rows, list) and rows and all(isinstance(row, dict) for row in rows))
    days = list(coverage)
    check([r["day"] for r in rows] == days[1:1+len(rows)])
    runs.validate(rows, False)
    # Reconstruct what was observable at each historical decision and measurement.
    # Never substitute a later correction for an earlier version.
    by_day = {}
    for event in attempts:
        if event["status"] == "OBSERVED":
            by_day.setdefault(event["session_date"], []).append(event)
    bounds = pit.grid(days[0], days[len(rows)])
    bound = []
    for i, row in enumerate(rows):
        check(set(row) <= {"day", "p", "b0", "b2", "rf", "trade", "cost", "turnover", "signal",
                           "nav", "gross_bp", "new_debt", "approval", "price_valid", "source",
                           "observed", "signal_at"})
        check(isinstance(row["source"], str) and row["source"].strip() and row["source"].lower().strip() != "test")
        check(type(row["signal"]) is bool and row["nav"] > 0)
        check(all(type(row[k]) is int and 0 <= row[k] <= 10**26 for k in ("nav","trade","new_debt")))
        cost = row.get("cost")
        check(cost is None or (type(cost) is int and 0 <= cost <= 10**26 and (row["trade"] or not cost)))
        check(all(type(row[k]) in (int, float) and math.isfinite(row[k]) for k in ("p","b0","b2","rf","turnover")))
        check(row["turnover"] >= 0 and all(row[k] > -1 for k in ("p","b0","b2","rf")))
        check(coverage[row["day"]]["adjacent_complete"] and pit.utc(row["observed"]) <= at)
        references = {}
        for day, field in ((days[i], "signal_at"), (days[i+1], "observed")):
            events = by_day.get(day, [])
            candidates = [(0, int(e["symbol"] == "SPY"),
                           *(pit.micros(pit.utc(e[k])) for k in
                             ("started_at","received_at","validated_at","committed_at"))) for e in events]
            vix, spy, _, _ = pit.select({day: bounds[day]}, candidates, pit.utc(row[field]))[0]
            check(vix is not None and spy is not None)
            references[field] = {"VIX": events[vix]["receipt"], "SPY": events[spy]["receipt"]}
        bound.append(dict(row, pit_receipts=references))
    return dict(request, rows=bound)


def latest(db):
    """A head token also protects previews against concurrent CLI appends."""
    with runs.connection(db) as conn:
        event = conn.execute(
            "SELECT request,input,result FROM status_events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
    if not event:
        return "", {"rows": []}, {}
    head, raw, result = event
    check(snap.digest(raw) == head)
    return head, json.loads(raw), json.loads(result)


def observation_state(result, rows, coverage):
    if (result["state"] in ("NOT_ENOUGH_OBSERVATIONS", "PROSPECTIVE_OBSERVING")
            and len(rows) < len(coverage) - 1):
        return "INPUT_BEHIND"
    return result["state"]


def unbound(rows):
    return [{k: v for k, v in item.items() if k != "pit_receipts"} for item in rows]


def monitor_approved(db, key, coverage, attempts, at):
    # Recheck immutable receipts. Never infer strategy returns or accept files from disk.
    head, prior, result = latest(db)
    if not head:
        return "WAITING_INPUT"
    request = {k: prior[k] for k in ("run_id", "synthetic", "side")}
    request["rows"] = unbound(prior["rows"])
    check(observations(request, key, coverage, attempts, at)["rows"] == prior["rows"])
    return observation_state(result, prior["rows"], coverage)


def candidate(db, key, coverage, attempts, at, side, row, risk, falsified):
    head, prior, result = latest(db)
    check(result.get("state") not in ("REVIEW_REQUIRED", "INVALIDATED"))
    check(prior.get("side", side) == side)
    check(not head or (prior["run_id"] == key and prior["synthetic"] is False))
    prefix = unbound(prior["rows"])
    request = dict(run_id=key, synthetic=False, side=side, rows=prefix + [row],
                   risk=risk, falsified=falsified)
    payload = observations(request, key, coverage, attempts, at)
    check(payload["rows"][:-1] == prior["rows"])
    return head, payload
