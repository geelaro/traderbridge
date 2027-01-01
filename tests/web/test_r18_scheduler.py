from threading import Event
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from api import r18_scheduler as scheduler
from api.main import create_app
from data import r18_forward as forward, pios_validation_snapshot as snap, pios_validation_runs as runs
from .test_briefings import HOST, OWNER, READER

URL = "/api/v1/config/r18"


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(snap, "BASE", tmp_path)
    monkeypatch.delenv("TRADERBRIDGE_R18_RUN", raising=False)
    monkeypatch.delenv("TRADERBRIDGE_SANDBOX", raising=False)
    monkeypatch.setenv("TRADERBRIDGE_DB", str(tmp_path/"dashboard.db"))
    monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", OWNER[1])
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
    db = tmp_path/"review/final/r18.db"
    runs.execute(db, dict(protocol=snap.HASH, rules=snap.RULES, level="L1"),
                 lambda: ("test", [], [], [], {}))
    monkeypatch.setattr(forward, "collect_due", lambda **kw: {})
    monkeypatch.setattr(forward, "coverage", lambda at: ({}, []))
    with TestClient(create_app(), base_url=HOST, client=("127.0.0.1", 5432),
                    headers={"Origin": HOST, "X-TraderBridge-Action":"confirm"}) as client:
        client.auth = OWNER
        yield client


def action(c, command, revision=""):
    return c.post(URL, json=dict(action=command, revision=revision))


def test_owner_only_and_no_get_writes(local):
    assert local.get(URL).json()["interval"] == 900
    assert local.get(URL).json()["enabled"] is False
    assert not scheduler.path().exists()


def test_interval_and_prior_schedule():
    assert scheduler.next_check({"due":0}) == 0
    assert scheduler.next_check({"due":1300}) == 1900
    assert scheduler.next_check({"due":1900, "interval":900}) == 1900


def test_only_local_owner_can_change_collection(local):
    assert local.get(URL, headers={"Forwarded":"for=remote"}).status_code == 403
    local.auth = READER
    assert local.get(URL).status_code == 403
    assert action(local, "collect").status_code == 403
    local.auth = OWNER
    local.headers.pop("Origin")
    assert action(local, "enable").status_code == 403
    assert not scheduler.path().exists()


def test_manual_preserves_switch_and_denies_sandbox(local, monkeypatch):
    manual = action(local, "collect").json()
    assert manual["last"]["manual"] and manual["last"]["outcome"] == "unchanged"
    assert not manual["enabled"] and manual["watch"]["collecting"]
    monkeypatch.setenv("TRADERBRIDGE_SANDBOX", "1")
    assert action(local, "enable").status_code == 409
    assert action(local, "collect").status_code == 409


def test_lifecycle_switch_and_single_flight(local, monkeypatch):
    started, release, finished = Event(), Event(), Event()
    calls = []

    def collect(*, manual, allowed, required_receipt):
        calls.append(manual)
        started.set()
        release.wait(6)
        calls.append(allowed())
        finished.set()
        return {}

    monkeypatch.setattr(forward, "collect_due", collect)
    try:
        rev = action(local, "enable").json()["revision"]
        assert started.wait(5)
        assert local.get(URL).json()["running"]
        assert action(local, "collect", rev).status_code == 409
        assert action(local, "disable").status_code == 409
        assert not action(local, "disable", rev).json()["enabled"]
    finally:
        release.set()
    assert finished.wait(5)
    assert calls == [False, False]


def test_automatic_restarts_and_reports_failure(local, monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("private failure")
    monkeypatch.setattr(forward, "collect_due", fail)
    scheduler.configure(True, "")
    with TestClient(create_app()):
        end = monotonic()+5
        while monotonic() < end and "last" not in scheduler.settings():
            sleep(.05)
        data = local.get(URL)
        assert data.json()["last"]["outcome"] == "failed"
        assert "private failure" not in data.text
    assert local.get(URL).json()["enabled"]


def test_preserves_observation_status_and_rejects_run_change(local, monkeypatch):
    state = action(local, "collect").json()
    assert state["last"]["outcome"] == "unchanged"
    import json
    db, _ = forward.research_target()
    file = db.parent / "watch.json"
    previous = json.loads(file.read_bytes())
    file.write_bytes(snap.encode(dict(previous, monitor="WAITING_INPUT")))
    monkeypatch.setattr(forward, "collect_due", lambda **kw: {"VIX":"NETWORK_ERROR"})
    result = action(local, "collect").json()
    assert result["last"]["outcome"] == "partial"
    assert result["watch"]["monitor"] == "WAITING_INPUT"
    scheduler.configure(True, "")
    monkeypatch.setenv("TRADERBRIDGE_R18_RUN", "other")
    runs.execute(snap.BASE/"other/r18.db", dict(protocol=snap.HASH, rules=snap.RULES,
                 level="L1", other=True), lambda: ("other", [], [], [], {}))
    assert "运行编号" in local.get(URL).json()["problem"]
    scheduler.poll(Event())
    assert not (snap.BASE/"other/watch.json").exists()
    assert scheduler.settings()["last"]["outcome"] == "failed"


@pytest.fixture
def draft(local, monkeypatch):
    from datetime import datetime
    import exchange_calendars as xc
    from data import pit_archive as pit

    at = pit.utc("2027-01-04T23:00:00Z")
    monkeypatch.setattr(pit, "now", lambda: at)
    monkeypatch.setattr(runs, "datetime", type("Clock", (datetime,), {"now": lambda tz: at}))
    events = []
    days = ["2026-12-31", "2027-01-04"]
    for day in days:
        stamp = day + "T21:15:00Z"
        for symbol in pit.FEEDS:
            events.append(dict(symbol=symbol, session_date=day, status="OBSERVED",
                               receipt=str(len(events)), calendar="XNYS "+xc.__version__,
                               started_at=stamp, received_at=stamp, validated_at=stamp, committed_at=stamp))
    monkeypatch.setattr(forward, "coverage", lambda at: (
        {d: dict(VIX=True, SPY=True, adjacent_complete=True,
                 status={s:"TIMELY" for s in pit.FEEDS}) for d in days}, events))
    row = dict(day=days[1], p=.001, b0=.002, b2=.001, rf=0, nav="9007199254740993",
               trade="0", cost=None, turnover=0, signal=False, gross_bp=10000, new_debt="0",
               source="isolated fixture", signal_at="2026-12-31T22:00:00Z",
               observed="2027-01-04T22:00:00Z")
    return dict(run_id=forward.research_target()[1], revision="", side="U", head="",
                row=row, risk=False, falsified=False), events


def test_web_observation_single_use_and_background(local, draft):
    body, events = draft
    db, _ = forward.research_target()
    def preview():
        response = local.post(URL+"/preview", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["receipts"]["observed"]["VIX"] == "2"
        return dict(token=response.json()["token"], verified=True)
    first, stale = preview(), preview()
    assert not forward.latest(db)[0]
    assert local.post(URL+"/confirm", json=dict(first, verified=False)).status_code == 422
    local.auth = READER
    assert local.post(URL+"/preview", json=body).status_code == 403
    assert local.post(URL+"/confirm", json=first).status_code == 403
    local.auth = OWNER
    assert local.post(URL+"/confirm", json=first).json()["monitor"] == "NOT_ENOUGH_OBSERVATIONS"
    for retry in (first, stale):
        assert local.post(URL+"/confirm", json=retry).status_code == 409
    assert local.get(URL).json()["watch"]["monitor"] == "NOT_ENOUGH_OBSERVATIONS"
    head, prior, _ = forward.latest(db)
    assert prior["rows"][0]["nav"] == 9007199254740993 and prior["confirmed_at"]
    assert local.get(URL).json()["strategy"]["count"] == 1
    scheduler.configure(True, "")
    scheduler.poll(Event())
    assert local.get(URL).json()["watch"]["monitor"] == "NOT_ENOUGH_OBSERVATIONS"
    events[0]["receipt"] = "changed"
    scheduler.change(lambda cfg: cfg.update(due=0))
    scheduler.poll(Event())
    assert local.get(URL).json()["watch"]["monitor"] == "INPUT_BLOCKED"
    assert forward.latest(db)[0] == head


def test_web_observation_stale_and_denied(local, draft, monkeypatch):
    body, events = draft
    url = URL+"/preview"
    for field, value in (("nav", 1.5), ("signal_at", "2027-01-04T16:00:00Z"), ("approval", True)):
        assert local.post(url, json=dict(body, row=dict(body["row"], **{field:value}))).status_code == 422
    assert local.post(url, json=body, headers={"Forwarded":"for=remote"}).status_code == 403
    token = local.post(url, json=body).json()["token"]
    events[0]["receipt"] = "changed"
    assert local.post(URL+"/confirm", json=dict(token=token, verified=True)).status_code == 409
    token = local.post(url, json=body).json()["token"]
    scheduler.configure(False, "")
    assert local.post(URL+"/confirm", json=dict(token=token, verified=True)).status_code == 409
    monkeypatch.setenv("TRADERBRIDGE_SANDBOX","1")
    assert local.post(url, json=body).status_code == 409
    assert not forward.latest(forward.research_target()[0])[0]


def test_web_appends_one_day_and_stops_on_risk(local, draft, monkeypatch):
    from datetime import datetime
    from data import pit_archive as pit
    body, events = draft
    preview = URL+"/preview"

    def approve():
        token = local.post(preview, json=body).json()["token"]
        return local.post(URL+"/confirm", json=dict(token=token, verified=True)).json()["monitor"]

    assert approve() == "NOT_ENOUGH_OBSERVATIONS"
    body["head"] = local.get(URL).json()["strategy"]["head"]
    at = pit.utc("2027-01-05T23:00:00Z")
    monkeypatch.setattr(pit, "now", lambda: at)
    monkeypatch.setattr(runs, "datetime", type("Clock", (datetime,), {"now": lambda tz: at}))
    coverage, _ = forward.coverage(at)
    coverage["2027-01-05"] = coverage["2027-01-04"]
    monkeypatch.setattr(forward, "coverage", lambda at: (coverage, events))
    stamp = "2027-01-05T21:15:00Z"
    for event in events[2:]:
        events.append(dict(event, session_date="2027-01-05", receipt=str(len(events)),
                           started_at=stamp, received_at=stamp, validated_at=stamp, committed_at=stamp))
    assert forward.checkpoint(False, forward.monitor_approved)["monitor"] == "INPUT_BEHIND"
    body["row"].update(day="2027-01-05", signal_at=body["row"]["observed"], observed="2027-01-05T22:00:00Z")
    assert local.post(preview, json=dict(body, side="L")).status_code == 422
    body["risk"] = True
    assert approve() == "REVIEW_REQUIRED"
    assert forward.checkpoint(False, forward.monitor_approved)["monitor"] == "REVIEW_REQUIRED"
    assert local.get(URL).json()["strategy"]["count"] == 2
