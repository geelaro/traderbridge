from datetime import datetime
import json
import os
from threading import Event
from time import monotonic

import pytest
from fastapi.testclient import TestClient

from api import archive_scheduler, briefing_scheduler
from api.main import create_app
from api.schemas.briefings import SGT
from briefing_sync import receiver, schedule
from briefing_sync.runtime import Rejected, credential, exclusive
from .test_briefing_sync import DAY, env, export, publish, rows, scheduled


def configure(env, monkeypatch):
    root, config, db = env
    _, _, cfg = scheduled(env, monkeypatch)
    cfg["schedule_mode"] = "backend"
    config.write_text(json.dumps(cfg))
    monkeypatch.setenv("TRADERBRIDGE_DB", str(db))
    monkeypatch.setenv("TRADERBRIDGE_BRIEFING_SYNC_CONFIG", str(config))
    return cfg


def test_default_off(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("background job created")

    monkeypatch.setattr(briefing_scheduler, "Thread", unexpected)
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/health").status_code == 200


def test_backend_workers_and_restart(env, monkeypatch):
    root, config, db = env
    cfg = configure(env, monkeypatch)
    publish(root, [export(), export("14:00")])
    finished = Event()
    runs = []
    original = schedule.run

    def capture(*args, **kwargs):
        result = original(*args, **kwargs)
        runs.append(result)
        finished.set()
        return result

    monkeypatch.setattr(schedule, "run", capture)
    monkeypatch.setattr(archive_scheduler, "run", lambda *_: pytest.fail("unexpected trading archive"))
    with TestClient(create_app()) as first, TestClient(create_app()) as second:
        assert finished.wait(6)
        assert first.get("/api/v1/health").is_success and second.get("/api/v1/health").is_success
        assert len(rows(db)) == 2
        assert first.post("/preview").status_code != 200
        with pytest.raises(Rejected, match="wrong_schedule_mode"):
            original(config, True, None, receiver.sync)
        other = root / "other.json"
        other.write_text(json.dumps(dict(cfg, schedule_mode="os")))
        with pytest.raises(Rejected, match="already_running"):
            original(other, True, None, receiver.sync)
        assert runs == [0]

    finished.clear()
    prior = "2025-01-01"
    publish(root, [export(day=prior), export("14:00", day=prior)], day=prior)
    with TestClient(create_app()):
        assert finished.wait(6)
        assert len(rows(db)) == 4
    assert runs == [0, 0]


def test_backend_stops_backoff(env, monkeypatch):
    root, config, db = env
    configure(env, monkeypatch)
    publish(root, [export()])
    completed = Event()
    original = receiver.sync

    def observe(*args, **kwargs):
        result = original(*args, **kwargs)
        completed.set()
        return result

    monkeypatch.setattr(receiver, "sync", observe)
    with TestClient(create_app()) as client:
        assert completed.wait(6)
        assert client.get("/api/v1/health").is_success
        assert len(rows(db)) == 1
        with pytest.raises(Rejected, match="already_running"):
            with exclusive(db):
                pass
        start = monotonic()
    assert monotonic() - start < 2
    with exclusive(db):
        pass


@pytest.mark.parametrize("change", [
    {"schedule_verified": False}, {"allow_import": False}, {"schedule_enabled": False},
    {"schedule_mode": "os"}, {"database": "wrong.db"},
])
def test_backend_closed_gates(env, monkeypatch, change):
    root, config, db = env
    cfg = configure(env, monkeypatch)
    config.write_text(json.dumps(dict(cfg, **change)))
    publish(root, [export()])
    briefing_scheduler.supervise(config, Event())
    assert not db.exists() and not list(root.glob("*.sqlite"))


def test_backend_revoke_before_confirm(env, monkeypatch):
    root, config, db = env
    cfg = configure(env, monkeypatch)
    publish(root, [export()])
    revoked = Event()
    original = receiver.post

    def revoke(*args):
        result = original(*args)
        if args[1] == "/preview":
            config.write_text(json.dumps(dict(cfg, allow_import=False)))
            revoked.set()
        return result

    monkeypatch.setattr(receiver, "post", revoke)
    with TestClient(create_app()):
        assert revoked.wait(6)
    assert not db.exists()


def test_credentials_not_exported(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    key = "BRIEFING_GITHUB_TOKEN"
    monkeypatch.delenv(key, raising=False)
    (tmp_path / key).write_text("sample-only\n")
    assert credential(key) == "sample-only"
    assert key not in os.environ


def test_next_boundary():
    times = ["09:00", "15:00"]
    now = datetime(2025, 1, 1, 15, tzinfo=SGT)
    assert briefing_scheduler.upcoming(now, times) == datetime(2025, 1, 2, 9, tzinfo=SGT)


def test_supervisor_does_not_rescan_same_slot(env, monkeypatch):
    _, config, _ = env
    configure(env, monkeypatch)
    calls = []
    waits = []
    stop = Event()

    def tick(seconds):
        waits.append(seconds)
        if len(waits) == 3:
            stop.set()

    def once(*args, **kwargs):
        calls.append(True)
        return 0

    monkeypatch.setattr(stop, "wait", tick)
    monkeypatch.setattr(schedule, "run", once)
    briefing_scheduler.supervise(config, stop)
    assert len(waits) == 3 and calls == [True]


def test_shutdown_notifies_receiver_before_waiting_for_warmup(tmp_path, monkeypatch):
    from api import main

    monkeypatch.setenv("TRADERBRIDGE_BRIEFING_SYNC_CONFIG", str(tmp_path / "sync.json"))
    monkeypatch.setenv("TRADERBRIDGE_DAILY_ARCHIVE", "1")
    monkeypatch.setenv("TRADERBRIDGE_TODAY_WARMUP", "1")
    monkeypatch.delenv("TRADERBRIDGE_SANDBOX", raising=False)
    started, stopped, warming = Event(), Event(), Event()
    signals = {}

    def receive(path, stop):
        signals["receiver"] = stop
        started.set()
        if stop.wait(5):
            stopped.set()

    def archive(stop):
        signals["archive"] = stop
        stop.wait(5)

    def warm(stop):
        signals["warmup"] = stop
        warming.set()
        assert stop.wait(5) and stopped.wait(5)

    monkeypatch.setattr(briefing_scheduler, "supervise", receive)
    monkeypatch.setattr(archive_scheduler, "supervise", archive)
    monkeypatch.setattr(main, "warm_today", warm)
    with TestClient(create_app()):
        assert started.wait(5) and warming.wait(5)
    assert signals["receiver"] is signals["archive"] is signals["warmup"]
