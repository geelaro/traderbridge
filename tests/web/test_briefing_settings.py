import os
import sqlite3
from contextlib import closing
from threading import Event

import pytest
import requests
from fastapi.testclient import TestClient

from api import briefing_scheduler
from api.main import create_app
from api.services import briefing_settings as service, briefing_vault as vault
from briefing_sync.runtime import Rejected, exclusive
from .test_briefing_archive import capture, write
from .test_briefing_sync import DAY, URL, env, export, github_client, github_response, mock_repository, publish, rows
from .test_briefings import HOST, READER

PATH = "/api/v1/config/briefing-sync"
TOKEN = "github_pat_private_sample"
BODY = dict(allow_import=True, repository="org/data", repository_id=42, token=TOKEN, revision="", allowed_sources=[URL])


@pytest.fixture
def dashboard(env, monkeypatch):
    root, config, db = env
    monkeypatch.setenv("LOCALAPPDATA", str(root))
    monkeypatch.setenv("TRADERBRIDGE_DB", str(db))
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
    publish(root, [export(), export("14:00")])
    transport = mock_repository(root, config, monkeypatch, [])
    monkeypatch.setattr(service, "remote", lambda: github_client(transport))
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


def test_github_session_proxy_timeout_and_redirect(monkeypatch):
    proxy = "http://127.0.0.1:7897"
    monkeypatch.setenv("HTTPS_PROXY", proxy)
    monkeypatch.setenv("ALL_PROXY", "http://unused.invalid")
    calls = []

    def send(request, **kwargs):
        calls.append(request.url)
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert kwargs["proxies"] == {"https": proxy}
        assert kwargs["timeout"] == 15 and kwargs["allow_redirects"] is False
        return github_response(302, {}, {"Location": "https://other.invalid/"})

    with service.remote() as client:
        assert isinstance(client, requests.Session) and not client.trust_env
        monkeypatch.setattr(client, "send", send)
        with pytest.raises(service.source.GitHubReadError) as error:
            service.source.snapshot(BODY, client, token=TOKEN)
    assert error.value.status == 302 and calls == ["https://api.github.com/repos/org/data"]
    with service.source.GitHubSession(timeout=10) as direct:
        assert not direct.trust_env and not direct.proxies


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_github_connection_timeout_is_redacted(dashboard, monkeypatch):
    c, db = dashboard

    def timeout(request):
        raise requests.ConnectTimeout(TOKEN)

    monkeypatch.setattr(service, "remote", lambda: github_client(timeout))
    result = c.post(PATH, json=dict(BODY, action="test"))
    assert result.status_code == 502 and TOKEN not in result.text
    assert not db.exists() and not vault.location(db).exists()


@pytest.mark.parametrize("status,headers,stage,hint", [
    (401, {}, "仓库信息", "过期"),
    (404, {}, "仓库信息", "私有仓库"),
    (403, {}, "目录", "Contents"),
    (403, {"X-RateLimit-Remaining": "0"}, "目录", "请求受限"),
    (429, {}, "目录", "请求受限"),
    (503, {}, "目录", "稍后重试"),
])
def test_github_diagnostics(status, headers, stage, hint, caplog):
    def respond(request):
        if stage == "目录" and request.url.endswith("/data"):
            return github_response(200, dict(private=True, full_name="org/data", id=42))
        return github_response(status, TOKEN, headers)

    with github_client(respond) as client:
        with pytest.raises(Rejected, match="github_unavailable") as caught:
            service.source.snapshot(BODY, client, token=TOKEN)
    message = service.reason(caught.value)
    assert stage in message and hint in message and str(status) in message
    assert TOKEN not in message + caplog.text


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_managed_github_error_after_retries(dashboard, monkeypatch):
    c, db = dashboard
    saved = c.post(PATH, json=dict(BODY, action="save", automatic=True))
    rev = saved.json()["state"]["revision"]
    methods = []

    def missing(request):
        methods.append(request.method)
        return github_response(404, TOKEN)

    monkeypatch.setattr(service, "remote", lambda: github_client(missing))
    test = c.post(PATH, json=dict(BODY, action="test", revision=rev, token=""))
    assert test.status_code == 409 and "HTTP 404" in test.json()["detail"] and TOKEN not in test.text
    stop = Event()
    monkeypatch.setattr(stop, "wait", lambda seconds: stop.set() if seconds == 10 else False)
    briefing_scheduler.managed_worker(stop)
    last = c.get(PATH).json()["last"]
    assert last["automatic"] and last["code"] == 2 and last["issue"] == test.json()["detail"]
    assert methods == ["GET"] * 4 and not db.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_manifest_alone_is_not_an_edition(dashboard, tmp_path, monkeypatch):
    c, db = dashboard
    repo = tmp_path / "upstream"
    publish(repo, [])
    config = repo / "config.json"
    config.write_text('{"directory":"unused"}')
    transport = mock_repository(repo, config, monkeypatch, [])
    monkeypatch.setattr(service, "remote", lambda: github_client(transport))
    result = c.post(PATH, json=dict(BODY, action="test"))
    assert "0 个简报版本文件" in result.json()["message"]
    rev = c.post(PATH, json=dict(BODY, action="save")).json()["state"]["revision"]
    last = c.post(PATH, json=dict(action="sync", revision=rev)).json()["state"]["last"]
    assert last["code"] == 1 and last["counts"] == {"not_acquired": 2}
    assert last["issue"] == "正式研究版等待补齐" and not db.exists()
    assert set(last["tiers"]) == {"briefings"}


def test_legacy_receipt_needs_matching_journal(tmp_path):
    db = tmp_path / "test.db"
    journal = tmp_path / "test.db.sync.sqlite"
    config = dict(allow_archive=True, allow_import=True)
    old = dict(code=1, issue="到期简报尚未全部确认", counts={"duplicate": 1, "not_acquired": 1})
    assert "tiers" not in service.display_last(db, config, old)
    assert not journal.exists()
    with closing(sqlite3.connect(journal, isolation_level=None)) as conn:
        conn.execute("CREATE TABLE results (name TEXT, status TEXT, version INTEGER)")
        conn.execute("INSERT INTO results VALUES ('archive/2025-01-02/0800-capture-v1.json', 'duplicate', 1)")
        assert "tiers" not in service.display_last(db, config, old)
        conn.execute("INSERT INTO results VALUES ('2025-01-02 08:00', 'not_acquired', NULL)")
        result = service.display_last(db, config, old)
        assert result["tiers"]["archive"]["counts"] == {"duplicate": 1}
        assert result["tiers"]["briefings"]["counts"] == {"not_acquired": 1}
        assert result["issue"] == "正式研究版等待补齐" and "tiers" not in old
        conn.execute("INSERT INTO results VALUES ('archive/2025-01-02 14:00', 'not_generated', NULL)")
        assert "tiers" not in service.display_last(db, config, old)


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
@pytest.mark.parametrize("published", [False, True])
def test_separate_archive_and_research_results(dashboard, tmp_path, monkeypatch, published):
    c, _ = dashboard
    repo = tmp_path / "upstream"
    write(repo, [capture(), capture(slot="14:00")])
    publish(repo, [export(), export("14:00")] if published else [])
    config = repo / "config.json"
    config.write_text('{"directory":"unused"}')
    respond = mock_repository(repo, config, monkeypatch, [])
    monkeypatch.setattr(service, "remote", lambda: github_client(respond))
    saved = c.post(PATH, json=dict(BODY, allow_archive=True, automatic=True, action="save"))
    rev = saved.json()["state"]["revision"]
    manual = c.post(PATH, json=dict(action="sync", revision=rev)).json()
    last = manual["state"]["last"]
    assert last["tiers"]["archive"]["status"] == "complete"
    assert last["tiers"]["archive"]["counts"] == {"archived_unverified": 2}
    assert last["tiers"]["archive"].get("visible_counts") == ({} if published else None)
    assert last["tiers"]["briefings"]["counts"] == ({"archived": 2} if published else {"not_acquired": 2})
    assert manual["message"] == ("已完成同步核对" if published else "正式研究版等待补齐")

    stop = Event()
    monkeypatch.setattr(service.schedule, "due", lambda *_: {(DAY, "08:00"), (DAY, "14:00")})
    monkeypatch.setattr(stop, "wait", lambda seconds: stop.set() if seconds == 10 else False)
    briefing_scheduler.managed_worker(stop)
    last = c.get(PATH).json()["last"]
    assert last["automatic"] and last["code"] == (0 if published else 1)
    assert last["tiers"]["archive"]["status"] == "complete"
    assert last["tiers"]["archive"]["counts"] == {"duplicate": 2}
    assert last["tiers"]["archive"].get("visible_counts") == ({} if published else None)
    research = last["tiers"]["briefings"]
    if published:
        assert research == dict(status="complete", counts={"duplicate": 2}, due_missing=0)
        assert last["counts"] == {"duplicate": 4}
    else:
        assert research == dict(status="waiting", counts={"not_acquired": 2}, due_missing=2)
        assert last["issue"] == "正式研究版等待补齐"


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_only_linked_originals_are_hidden(dashboard, tmp_path, monkeypatch):
    c, db = dashboard
    repo = tmp_path / "upstream"
    # Same day and text, but the noon original has a different publication time.
    write(repo, [capture(), dict(capture(slot="14:00"), published_at=DAY+"T14:01:00+08:00")])
    publish(repo, [export(), export("14:00")])
    config = repo / "config.json"
    config.write_text('{"directory":"unused"}')
    respond = mock_repository(repo, config, monkeypatch, [])
    monkeypatch.setattr(service, "remote", lambda: github_client(respond))
    saved = c.post(PATH, json=dict(BODY, allow_archive=True, action="save"))
    rev = saved.json()["state"]["revision"]
    for result in ("archived_unverified", "duplicate"):
        last = c.post(PATH, json=dict(action="sync", revision=rev)).json()["state"]["last"]
        assert last["tiers"]["archive"]["counts"] == {result: 2}
        assert last["tiers"]["archive"]["visible_counts"] == {result: 1}
        assert len(rows(db)) == 2


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_managed_manual_sync_during_backoff(dashboard, monkeypatch):
    c, db = dashboard
    saved = c.post(PATH, json=dict(BODY, action="save", automatic=True))
    rev = saved.json()["state"]["revision"]
    stop = Event()
    original = service.receiver.sync
    passes = []

    def receive(*args, **kwargs):
        with pytest.raises(Rejected, match="already_running"):
            with exclusive(db):
                pass
        passes.append("scheduled_config" in kwargs)
        return original(*args, **kwargs)

    def wait(seconds):
        if seconds == 10:
            stop.set()
        elif len(passes) == 1:
            with pytest.raises(Rejected, match="already_running"):
                with exclusive(db, ".briefing-worker.lock"):
                    pass
            manual = c.post(PATH, json=dict(action="sync", revision=rev))
            assert manual.json()["state"]["last"]["counts"] == {"duplicate": 2}
        return stop.is_set()

    monkeypatch.setattr(service.receiver, "sync", receive)
    monkeypatch.setattr(service.schedule, "due", lambda *_: {("2099-01-01", "08:00")})
    monkeypatch.setattr(stop, "wait", wait)
    briefing_scheduler.managed_worker(stop)
    assert passes == [True, False, True, True]
    assert len(rows(db)) == 2
    last = c.get(PATH).json()["last"]
    assert last["automatic"] and last["tiers"]["briefings"]["due_missing"] == 1
    assert last["tiers"]["briefings"]["status"] == "waiting"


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
