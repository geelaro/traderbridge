import os
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from api import briefing_scheduler
from api.main import create_app
from api.services import briefing_settings as service, briefing_vault as vault
from .test_briefing_sync import URL, env, export, mock_repository, publish, rows
from .test_briefings import HOST, READER

PATH = "/api/v1/config/briefing-sync"
TOKEN = "github_pat_private_sample"
BODY = dict(repository="org/data", repository_id=42, token=TOKEN, revision="", allowed_sources=[URL])


@pytest.fixture
def dashboard(env, monkeypatch):
    root, config, db = env
    monkeypatch.setenv("LOCALAPPDATA", str(root))
    monkeypatch.setenv("TRADERBRIDGE_DB", str(db))
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
    publish(root, [export(), export("14:00")])
    transport = mock_repository(root, config, monkeypatch, [])
    monkeypatch.setattr(service, "remote", lambda: httpx.Client(transport=transport))
    client = TestClient(create_app(), base_url=HOST, client=("127.0.0.1", 5555),
                        headers={"Origin": HOST, "X-TraderBridge-Action": "confirm"})
    client.auth = ("owner", "synthetic-owner-only")
    yield client, db
    client.close()


def test_owner_and_secret_redaction(dashboard):
    c, db = dashboard
    assert c.get(PATH, auth=READER).status_code == 403
    assert c.get(PATH, headers={"Forwarded":"for=localhost"}).status_code == 403
    assert c.post(PATH, json=BODY, headers={"Origin":""}).status_code == 403
    bad = c.post(PATH, json=dict(BODY, action="save", allowed_sources=["bad"]))
    assert bad.status_code == 422 and TOKEN not in bad.text


@pytest.mark.skipif(os.name != "nt", reason="Windows managed scheduler")
def test_managed_sync_uses_dashboard_stop(monkeypatch):
    from api import main

    started, stopped = Event(), Event()
    signals = {}

    async def manage(stop):
        import asyncio
        signals["sync"] = stop
        started.set()
        if await asyncio.to_thread(stop.wait, 5):
            stopped.set()

    def warm(stop):
        signals["warmup"] = stop
        assert stop.wait(5) and stopped.wait(5)

    monkeypatch.setenv("TRADERBRIDGE_TODAY_WARMUP", "1")
    monkeypatch.delenv("TRADERBRIDGE_SANDBOX", raising=False)
    monkeypatch.setattr(briefing_scheduler, "managed_loop", manage)
    monkeypatch.setattr(main, "warm_today", warm)
    with TestClient(create_app()):
        assert started.wait(5)
    assert signals["sync"] is signals["warmup"]


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_encrypted_manual_and_scheduled(dashboard, monkeypatch):
    c, db = dashboard
    path = vault.location(db)
    assert c.post(PATH, json=dict(BODY, action="test")).is_success
    assert not path.exists() and not db.exists()
    saved = c.post(PATH, json=dict(BODY, action="save"))
    assert saved.is_success and TOKEN not in saved.text
    assert TOKEN.encode() not in path.read_bytes() and vault.load(db)["token"] == TOKEN
    assert "owner" not in vault.load(db)
    assert c.post(PATH, json=dict(BODY, action="clear")).status_code == 409
    rev = saved.json()["state"]["revision"]
    for name in ["archived", "duplicate"]:
        result = c.post(PATH, json=dict(action="sync", revision=rev))
        assert result.json()["state"]["last"]["counts"] == {name: 2}
        assert len(rows(db)) == 2
    auto = c.post(PATH, json=dict(BODY, action="save", revision=rev, token="", automatic=True))
    assert auto.is_success
    rev = auto.json()["state"]["revision"]
    stop = Event()
    monkeypatch.setattr(service.schedule, "due", lambda *_: set())
    monkeypatch.setattr(stop, "wait", lambda _: stop.set())
    briefing_scheduler.managed_worker(stop)
    assert c.get(PATH).json()["last"]["automatic"]
    assert len(rows(db)) == 2
    assert c.post(PATH, json=dict(action="disable", revision=rev)).is_success
    assert "owner" not in vault.load(db)
    rev = c.get(PATH).json()["revision"]
    assert c.post(PATH, json=dict(action="clear", revision=rev)).is_success
    assert not path.exists() and len(rows(db)) == 2
