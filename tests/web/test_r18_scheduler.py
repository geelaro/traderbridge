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

    def collect(*, manual, allowed):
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
