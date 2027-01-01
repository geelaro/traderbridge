"""A local calendar, immutable receipts and approved simulated research rows only."""
from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

from data import pit_archive as pit, r18_forward as forward
from data import pios_validation_runs as runs, pios_validation_snapshot as snap
from scripts import r18_watch as watch


def test_close_retry_and_duplicate(monkeypatch, tmp_path):
    monkeypatch.setattr(pit, "ROOT", tmp_path)
    monkeypatch.setattr(pit, "BASE", tmp_path / "pit")
    clock = ["2026-12-31T21:29:00Z"]
    monkeypatch.setattr(pit, "now", lambda: pit.utc(clock[0]))
    events = []
    view = {"coverage":{"2026-12-31":{"VIX":None,"SPY":True}}, "attempts":events}
    monkeypatch.setattr(pit, "report", lambda *_, **kwargs: view)

    def capture(symbol, day):
        events.append(dict(symbol=symbol, started_at=clock[0]))
        return "STALE"

    monkeypatch.setattr(pit, "capture", capture)
    assert forward.collect_due() == {}
    clock[0] = "2026-12-31T21:30:00Z"
    assert forward.collect_due() == {"VIX":"STALE"}
    assert forward.collect_due() == {}
    clock[0] = "2027-01-01T03:30:00Z"
    assert forward.collect_due() == {"VIX":"STALE"}
    clock[0] = "2027-01-04T13:30:00Z"
    assert forward.collect_due() == {"VIX":"STALE"}
    clock[0] = "2027-01-04T14:30:00Z"
    assert forward.collect_due() == {}
    assert len(events) == 3
    clock[0] = "2026-12-31T21:10:00Z"
    events.clear()
    assert forward.collect_due(manual=True, allowed=lambda: False) == {}
    assert forward.collect_due(manual=True) == {"VIX":"STALE"}
    assert forward.collect_due(manual=True) == {}
    clock[0] = "2027-01-04T14:30:00Z"
    assert forward.collect_due(manual=True) == {}


@pytest.fixture
def feed(tmp_path, monkeypatch):
    monkeypatch.setattr(snap, "BASE", tmp_path)
    monkeypatch.delenv("TRADERBRIDGE_R18_RUN", raising=False)
    db = tmp_path/"review/final/r18.db"
    key = runs.execute(db, dict(protocol=snap.HASH, rules=snap.RULES, level="L1"),
                       lambda: ("test", [], [], [], {}))
    at = pit.utc("2027-01-04T23:00:00Z")
    monkeypatch.setattr(pit, "now", lambda: at)
    events = []
    for day in ["2026-12-31", "2027-01-04"]:
        for symbol in pit.FEEDS:
            stamp = day+"T21:15:00Z"
            events.append(dict(symbol=symbol, session_date=day, status="OBSERVED", receipt=str(len(events)),
                               started_at=stamp, received_at=stamp, validated_at=stamp, committed_at=stamp))
    import exchange_calendars as xc
    for e in events:
        e["calendar"] = "XNYS "+xc.__version__
    monkeypatch.setattr(pit, "replay", lambda: events)
    monkeypatch.setattr(runs, "datetime", type("Clock", (datetime,), {"now":lambda tz:at}))
    row = dict(day="2027-01-04", p=.001, b0=.002, b2=.001, rf=0, nav=100000000,
               trade=0, cost=None, turnover=0, signal=False, gross_bp=10000, new_debt=0,
               approval=True, price_valid=True, source="fixture", signal_at="2026-12-31T22:00:00Z",
               observed="2027-01-04T22:00:00Z")
    return db, dict(run_id=key, synthetic=False, side="U", rows=[row]), events


def publish(db, request):
    (db.parent/"observations.approved.json").write_text(json.dumps(request))


def test_forward_watch_and_sticky_pause(feed):
    db, request, _ = feed
    assert watch.tick(False, True)["monitor"] == "WAITING_INPUT"
    publish(db, request)
    report = watch.tick(False, True)
    assert report["complete"] == 2 and report["pairs"] == 1
    assert report["monitor"] == "NOT_ENOUGH_OBSERVATIONS"
    assert watch.tick(False, True) == report
    with sqlite3.connect(db) as conn:
        raw, = conn.execute("SELECT input FROM status_events").fetchone()
        assert json.loads(raw)["rows"][0]["pit_receipts"]["signal_at"]["VIX"] == "0"
        assert conn.execute("SELECT COUNT(*) FROM status_events").fetchone()[0] == 1
    publish(db, dict(request, risk=True))
    assert watch.tick(False, True)["monitor"] == "REVIEW_REQUIRED"
    publish(db, request)
    assert watch.tick(False, True)["monitor"] == "REVIEW_REQUIRED"
    request["rows"][0]["nav"] += 1
    publish(db, request)
    assert watch.tick(False, True)["monitor"] == "INPUT_BLOCKED"


@pytest.mark.parametrize("field,value", [("approval",False), ("day","2027-01-05"), ("trade",1.5),
                                         ("p",float("nan")), ("signal_at","2026-12-31T21:01:00Z")])
def test_block_before_writing(feed, field, value):
    db, request, _ = feed
    request["rows"][0][field] = value
    publish(db, request)
    assert watch.tick(False, True)["monitor"] == "INPUT_BLOCKED"
    assert runs.status(db, request["run_id"])["monitor"] == "NOT_RUN"


def test_gap(feed):
    db, request, events = feed
    events.pop()
    publish(db, request)
    result = watch.tick(False, True)
    assert result["monitor"] == "INPUT_BLOCKED" and result["pairs"] == 0
    assert result["gaps"] == ["2027-01-04"]
    assert result["gap_details"] == [dict(
        day="2027-01-04", deadline="2027-01-05T14:30:00+00:00",
        missing={"SPY": dict(status="PENDING", last_status=None, last_attempt=None)},
    )]


def test_gap_summary_keeps_last_ten_and_separates_receipt_from_transport():
    days = list(pit.grid("2027-03-01", "2027-03-19"))
    rows = {day: dict(VIX=None, SPY=True, adjacent_complete=False,
                      deadline="2027-03-22T13:30:00+00:00",
                      status=dict(VIX="MISSING", SPY="TIMELY")) for day in reversed(days)}
    attempts = [
        dict(session_date=days[-1], symbol="VIX", status=code, started_at=stamp, receipt="PRIVATE")
        for code, stamp in [("STALE", "2027-03-19T20:30:00Z"), ("HTTP_ERROR", "2027-03-19T22:00:00Z")]
    ]
    summary = forward.summary(rows, attempts)
    assert summary["expected"] == len(days) and summary["complete"] == 0
    assert [r["day"] for r in summary["gap_details"]] == summary["gaps"] == days[-10:]
    assert summary["gap_details"][-1]["missing"] == {"VIX": dict(
        status="MISSING", last_status="HTTP_ERROR", last_attempt="2027-03-19T22:00:00Z")}
    assert "PRIVATE" not in json.dumps(summary)
    assert forward.summary({}, [])["gap_details"] == []


def test_continuous_windows_and_invalidation(feed, monkeypatch):
    # Simulated receipt clock and temporary run. Never use the live receipt store.
    db, request, events = feed
    events.clear()
    import exchange_calendars as xc
    days = list(pit.grid(forward.FIRST, "2028-02-01").items())[:253]
    assert len(days) == 253
    sample = request["rows"][0]
    request["rows"] = []
    clock = [None]
    monkeypatch.setattr(pit, "now", lambda: clock[0])
    monkeypatch.setattr(runs, "datetime", type("Clock", (datetime,), {"now":lambda tz:clock[0]}))
    for i, (day, (close, _)) in enumerate(days):
        clock[0] = datetime.fromtimestamp(close/1_000_000, timezone.utc) + timedelta(minutes=45)
        stamp = clock[0].isoformat()
        for symbol in pit.FEEDS:
            events.append(dict(symbol=symbol, session_date=day, status="OBSERVED", receipt=str(len(events)),
                               calendar="XNYS "+xc.__version__, started_at=stamp, received_at=stamp,
                               validated_at=stamp, committed_at=stamp))
        if i:
            request["rows"].append(dict(sample, day=day, p=.001*(-1)**i, b0=.001*(-1)**i+.0002,
                                        b2=.001*(-1)**i+.0001, signal_at=previous, observed=stamp,
                                        trade=100000, cost=10, turnover=.001, signal=True))
        previous = stamp
        if i not in (63, 126, 252):
            continue
        publish(db, request)
        status = watch.tick(False, True)
        assert status["pairs"] == i
        assert status["monitor"] == {63:"NOT_ENOUGH_OBSERVATIONS",126:"REVIEW_REQUIRED",252:"INVALIDATED"}[i]
        outcome = runs.status(db, request["run_id"])["monitor"]
        assert outcome["windows"][str(i)]["n"] == i
    publish(db, dict(request, rows=request["rows"][:63]))
    assert watch.tick(False, True)["monitor"] == "INPUT_BLOCKED"
    assert runs.status(db, request["run_id"])["monitor"]["state"] == "INVALIDATED"


@pytest.mark.parametrize("manual", [False, True])
def test_truncation_blocks_capture_before_network(feed, monkeypatch, manual):
    db, _, events = feed
    monkeypatch.setattr(pit, "ROOT", db.parent)
    monkeypatch.setattr(pit, "BASE", db.parent / "pit")
    watch.tick(False, False)
    target = db.parent / "watch.json"
    before = target.read_bytes()
    missing = events.pop()
    calls = []
    monkeypatch.setattr(pit, "capture", lambda *args: calls.append(args) or "STALE")
    with pytest.raises(ValueError):
        forward.checkpoint(True, manual=manual)
    assert not calls
    assert target.read_bytes() == before

    # A restored anchor remains valid when another collector has appended since.
    events.append(missing)
    events.append(dict(missing, receipt="4", status="STALE"))
    assert forward.checkpoint(True, manual=manual)["head"] == "4"
    assert not calls


def test_truncation_keeps_checkpoint(feed):
    db, _, events = feed
    watch.tick(False, False)
    target = db.parent / "watch.json"
    before = target.read_bytes()
    events.pop()
    with pytest.raises(ValueError):
        watch.tick(False, True)
    assert target.read_bytes() == before


def test_foreground_retries_without_disclosing_input(monkeypatch, capsys):
    import sys
    monkeypatch.setattr(sys, "argv", ["r18_watch", "--watch", "--collect", "--monitor"])
    monkeypatch.setattr(watch, "setup_runtime", lambda: None)
    passes = []

    def tick(collect, monitor):
        passes.append((collect, monitor))
        if len(passes) == 1:
            raise ValueError("private input")
        return dict(capture={}, monitor="WAITING_INPUT")

    def stop(seconds):
        assert seconds == 900
        if len(passes) == 2:
            raise KeyboardInterrupt()

    monkeypatch.setattr(watch, "tick", tick)
    monkeypatch.setattr(watch.time, "sleep", stop)
    with pytest.raises(KeyboardInterrupt):
        watch.main()
    output = capsys.readouterr().out
    assert "private input" not in output and "BLOCKED" in output and "WAITING_INPUT" in output
    assert passes == [(True, True), (True, True)]
