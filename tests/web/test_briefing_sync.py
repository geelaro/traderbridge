from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
import sqlite3
import subprocess
import sys
from urllib.parse import urlsplit

import httpx2
import pytest
import requests

from analysis.briefing_delta import content_digest
from briefing_sync import receiver as r

DAY = "2025-01-02"
URL = "https://chatgpt.com/c/synthetic"


def export(slot="08:00", version=1, day=DAY):
    morning = slot == "08:00"
    text = f"# 合成 {slot} {version}\r\n[来源](https://example.org)"
    item = dict(day=day, slot=slot, source=URL, source_id=day+slot,
                message_id=f"fake-{day}-{slot}-{version}", schema_version="1",
                source_version=version, event_at=day+"T07:00:00+08:00",
                published_at=day+"T"+slot+":00+08:00",
                acquired_at=day+("T18:00:00Z" if morning else "T07:00:00Z"),
                complete=True, content=text, original_bytes=len(text.encode()),
                content_sha256=content_digest(text))
    if not morning:
        item.update(baseline_source_id=day+"08:00", baseline_source_version=1,
                    baseline_sha256=export(day=day)["content_sha256"])
    return item


def publish(root, items, n=1, day=DAY):
    folder = root / "briefings" / day
    folder.mkdir(parents=True, exist_ok=True)
    doc = dict(day=day, schema_version="1")
    for slot in r.SLOTS:
        hashes = []
        for item in items:
            if item["slot"] != slot:
                continue
            path = folder / f"{slot.replace(':','')}-v{item['source_version']}.json"
            path.write_bytes(json.dumps(item).encode())
            hashes.append(sha256(path.read_bytes()).hexdigest())
        doc[slot] = hashes or "not_acquired"
    (folder / f"manifest-v{n}.json").write_text(json.dumps(doc))


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("TRADERBRIDGE_OWNER_PASSWORD", "BRIEFING_OWNER_PASSWORD"):
        monkeypatch.setenv(name, "synthetic-owner-only")
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", "synthetic-reader-only")
    monkeypatch.setenv("TRADERBRIDGE_SANDBOX", "1")
    config = tmp_path / "config.json"
    db = tmp_path / "test.db"
    config.write_text(json.dumps(dict(directory=str(tmp_path), database=str(db),
                                      allowed_sources=[URL], allow_import=True)))
    return tmp_path, config, db


def rows(db):
    with sqlite3.connect(db) as c:
        return c.execute("SELECT day,slot,version,baseline FROM research_briefings ORDER BY 1,2,3").fetchall()


def test_cli(env):
    root, config, db = env
    publish(root, [export(), export(version=2), export("14:00")])
    day = "2025-01-01"
    publish(root, [export(day=day), export("14:00", day=day)], day=day)
    cmd = [sys.executable, "-m", "briefing_sync", str(config)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert "pending_import" in result.stdout and "pending_baseline" in result.stdout, result.stderr
    assert not db.exists() and not list(root.glob("*.sqlite"))
    for _ in range(2):
        subprocess.run(cmd+["--apply"], check=True)
    assert rows(db) == [(day, "08:00", 1, None), (day, "14:00", 1, 1),
                        (DAY, "08:00", 1, None), (DAY, "08:00", 2, None), (DAY, "14:00", 1, 1)]


def test_late_and_conflict(env, capsys):
    root, config, db = env
    noon = export("14:00")
    publish(root, [noon])
    for _ in range(2):
        assert r.sync(config, True, None) == 1
        assert "pending_baseline" in capsys.readouterr().out
        assert not db.exists()
    publish(root, [export(), noon], 2)
    assert r.sync(config, True, None) == 0
    publish(root, [export(), export(version=2), noon], 3)
    assert r.sync(config, True, None) == 0
    for change in (dict(baseline_source_version=2), dict(content="different")):
        publish(root, [export(), export(version=2), dict(noon, **change)], 3)
        assert r.sync(config, True, None) == 1
        assert "source_conflict" in capsys.readouterr().out
    assert rows(db)[-1][-1] == 1


@pytest.mark.parametrize("change", [
    dict(complete=False), dict(original_bytes=1), dict(content_sha256="0"*64),
    dict(acquired_at="2999-01-01T00:00:00Z"), dict(event_at=None),
    dict(slot="09:00"), dict(source=URL+"other"), dict(published_at="2025-01-02T09:00:00"),
])
def test_invalid(change):
    with pytest.raises(r.Rejected):
        r.parse(json.dumps(dict(export(), **change)).encode(), DAY, "08:00", 1, [URL])


@pytest.mark.parametrize("timeout", [requests.ReadTimeout, httpx2.ReadTimeout])
def test_restart(env, monkeypatch, timeout):
    root, config, db = env
    publish(root, [export(), export("14:00")])
    original = r.post

    def lost(*args):
        result = original(*args)
        if args[1] == "/confirm":
            raise timeout("lost")
        return result

    monkeypatch.setattr(r, "post", lost)
    assert r.sync(config, True, None) == 1
    monkeypatch.setattr(r, "post", original)
    assert r.sync(config, True, None) == 0
    assert len(rows(db)) == 2


def test_race(env):
    root, config, db = env
    publish(root, [export(), export("14:00")])
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: r.sync(config, True, None), range(2)))
    assert r.sync(config, True, None) == 0
    assert len(rows(db)) == 2


def test_access(env, monkeypatch):
    root, config, db = env
    publish(root, [export()])
    with r.local_client(db, lambda: None) as client:
        client.auth = ("reader", os.environ["TRADERBRIDGE_READER_PASSWORD"])
        assert client.post("/preview", json=export()).status_code == 403
    original = r.post

    def revoke(*args):
        result = original(*args)
        if args[1] == "/preview":
            config.write_text(json.dumps(dict(json.loads(config.read_text()), allow_import=False)))
        return result

    monkeypatch.setattr(r, "post", revoke)
    with pytest.raises(r.Rejected, match="disabled"):
        r.sync(config, True, None)
    assert not db.exists()


def github_response(status, data, headers=None):
    response = requests.Response()
    response.status_code = status
    response.headers.update(headers or {})
    response._content = json.dumps(data).encode()
    return response


def github_client(respond):
    client = r.GitHubSession(timeout=20)

    def send(request, **kwargs):
        assert request.method == "GET"
        assert urlsplit(request.url).netloc == "api.github.com"
        assert request.url.startswith("https://")
        assert request.headers["Authorization"].startswith("Bearer ")
        assert kwargs["allow_redirects"] is False and kwargs["timeout"] == 20
        return respond(request)

    client.send = send
    return client


def test_private(env, monkeypatch):
    monkeypatch.setenv("BRIEFING_GITHUB_TOKEN", "synthetic")
    with github_client(lambda req: github_response(200, {"private": False})) as client:
        with pytest.raises(r.Rejected, match="unauthorized"):
            r.snapshot({"repository": "sample/private"}, client)


def test_manual_versions_and_baseline_conflict(env, capsys):
    from api.main import create_app, get_cache
    from fastapi.testclient import TestClient
    from types import SimpleNamespace

    root, config, db = env
    app = create_app()
    app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=db)
    path = "/api/v1/research/briefings"
    with TestClient(app, base_url=r.HOST, headers={
            "Origin": r.HOST, "X-TraderBridge-Action": "confirm"}) as client:
        client.auth = ("owner", os.environ["BRIEFING_OWNER_PASSWORD"])
        for slot in r.SLOTS:
            item = export(slot)
            body = {k: item[k] for k in ("day", "slot", "source", "event_at", "acquired_at", "content")}
            if slot == "08:00":
                body.update(content="manual", acquired_at=DAY+"T01:00:00Z")
            token = client.post(path+"/preview", json=body).json()["token"]
            assert client.post(path+"/confirm", json={"token": token}).status_code == 200
        publish(root, [export(), export("14:00")])
        assert r.sync(config, True, None) == 1
        assert "source_conflict" in capsys.readouterr().out
        assert rows(db)[-1][-1] == 1
        item = dict(export("14:00"), source_id="new-edition", content="update https://example.org")
        item.update(content_sha256=content_digest(item["content"]), original_bytes=len(item["content"]))
        with r.local_client(db, lambda: None) as receiver:
            r.reconcile(receiver, r.Export.model_validate(item), True)
        result = client.get(path+"/edition", params=dict(day=DAY, slot="14:00", version=2)).json()
        assert result["baseline"] == 2 and result["content"] == item["content"]


def test_missing_and_unknown_source(env, capsys):
    root, config, db = env
    noon = dict(export("14:00"), baseline_source_id="missing")
    publish(root, [export(), noon])
    assert r.sync(config, True, None) == 1
    assert "pending_baseline" in capsys.readouterr().out
    assert len(rows(db)) == 1
    (root / "briefings" / DAY / "0800-v1.json").unlink()
    assert r.sync(config, True, None) == 1
    assert "missing_version" in capsys.readouterr().out


def mock_repository(root, config, monkeypatch, fetched):
    import base64
    settings = json.loads(config.read_text())
    del settings["directory"]
    config.write_text(json.dumps(dict(settings, repository="org/data", repository_id=42)))
    monkeypatch.setenv("BRIEFING_GITHUB_TOKEN", "fake")
    blobs = {f"{i:040x}": p for i, p in enumerate(p for p in root.rglob("*.json") if p != config)}

    def fake(request):
        path = urlsplit(request.url).path
        if path.endswith("/data"):
            data = dict(private=True, full_name="org/data", id=42)
        elif "/trees/" in path:
            data = dict(truncated=False, tree=[
                dict(path=p.relative_to(root).as_posix(), size=p.stat().st_size, mode="100644", sha=k)
                for k, p in blobs.items()])
        else:
            key = path.split("/")[-1]
            fetched.append(blobs[key].relative_to(root).as_posix())
            data = dict(sha=key, encoding="base64", content=base64.b64encode(blobs[key].read_bytes()).decode())
        return github_response(200, data)

    return fake


def test_github_retry(env, monkeypatch):
    root, config, db = env
    publish(root, [export(), export("14:00")])
    transport = mock_repository(root, config, monkeypatch, [])

    def offline(request):
        raise requests.ConnectionError("offline")

    with github_client(offline) as client:
        with pytest.raises(requests.ConnectionError):
            r.sync(config, True, client)
        assert not db.exists()
    with github_client(transport) as client:
        assert r.sync(config, True, client) == 0
        assert len(rows(db)) == 2


def test_confirm_rechecks_mapping(env):
    root, config, db = env
    publish(root, [export()])
    r.sync(config, True, None)
    with r.local_client(db, lambda: None) as client:
        token = r.post(client, "/preview", export("14:00"))["token"]
        # Simulate an inconsistent restore between preview and confirm.
        with sqlite3.connect(db) as connection:
            connection.execute("UPDATE briefing_sources SET source_id='unrelated'")
        with pytest.raises(r.Rejected, match="pending_baseline"):
            r.post(client, "/confirm", {"token": token})
    assert len(rows(db)) == 1


def test_exit_after_commit(env):
    root, config, db = env
    publish(root, [export(), export("14:00")])
    script = """
from utils.bootstrap import setup_runtime
setup_runtime()
import os, sys
from briefing_sync import receiver
original = receiver.post
def crash(*args):
    response = original(*args)
    if args[1] == '/confirm':
        os._exit(42)
    return response
receiver.post = crash
receiver.main()
"""
    assert subprocess.run([sys.executable, "-c", script, config, "--apply"]).returncode == 42
    assert len(rows(db)) == 1
    assert r.sync(config, True, None) == 0
    assert len(rows(db)) == 2


def test_pending_only_dry_run(env, monkeypatch, capsys):
    root, config, db = env
    config.write_text(json.dumps(dict(json.loads(config.read_text()), allow_import=False)))
    publish(root, [])
    pending = root / "pending" / DAY
    pending.mkdir(parents=True)
    for slot in ("0800", "1400"):
        (pending / f"{slot}-raw-v1.json").write_text("synthetic sentinel")
    expected = [f"{DAY} {slot} not_acquired PIOS - baseline -" for slot in r.SLOTS]
    for _ in range(2):
        result = subprocess.run([sys.executable, "-m", "briefing_sync", config],
                                capture_output=True, text=True)
        assert result.returncode == 1
        assert result.stdout.splitlines() == expected
        assert not db.exists() and not list(root.glob("*.sqlite"))

    fetched = []
    transport = mock_repository(root, config, monkeypatch, fetched)
    with github_client(transport) as client:
        for _ in range(2):
            assert r.sync(config, False, client) == 1
            assert capsys.readouterr().out.splitlines() == expected
            assert not db.exists() and not list(root.glob("*.sqlite"))
    assert fetched == [f"briefings/{DAY}/manifest-v1.json"] * 2


def scheduled(env, monkeypatch):
    from briefing_sync import schedule
    from datetime import datetime

    root, config, db = env
    settings = dict(json.loads(config.read_text()), schedule_mode="os", schedule_enabled=True, schedule_verified=True)
    config.write_text(json.dumps(settings))

    class Clock:
        @staticmethod
        def now(tz):
            return datetime.fromisoformat(DAY+"T07:00:00+00:00").astimezone(tz)

    monkeypatch.setattr(schedule, "datetime", Clock)
    return schedule, config, settings


def test_due_singapore():
    from briefing_sync.schedule import due
    from datetime import datetime

    times = ["09:00", "15:00"]
    am = (DAY, "08:00")
    assert due(datetime.fromisoformat(DAY+"T01:00:00+00:00"), times) == {am}
    assert due(datetime.fromisoformat(DAY+"T07:00:00+00:00"), times) == {am, (DAY, "14:00")}
    assert due(datetime.fromisoformat(DAY+"T07:00:00+00:00"), ["09:10", "15:30"]) == {am}
    assert due(datetime.fromisoformat(DAY+"T00:59:00+00:00"), times) == {
        ("2025-01-01", slot) for slot in r.SLOTS}


def test_scheduled_cli(env, monkeypatch):
    root, config, db = env
    publish(root, [export(), export("14:00")])
    cmd = [sys.executable, "-m", "briefing_sync", config, "--scheduled"]

    def invoke(*args):
        result = subprocess.run(cmd + list(args), capture_output=True, text=True)
        assert "synthetic-owner-only" not in result.stdout + result.stderr
        assert "https://chatgpt.com" not in result.stdout + result.stderr
        return result.stdout

    assert "schedule_disabled" in invoke("--apply")
    _, _, cfg = scheduled(env, monkeypatch)
    cfg["schedule_verified"] = False
    config.write_text(json.dumps(cfg))
    assert "preflight_only" in invoke()
    assert "schedule_not_authorized" in invoke("--apply")
    assert not db.exists()


def test_scheduled_restart_and_lock(env, monkeypatch, capsys):
    root, config, db = env
    schedule, _, _ = scheduled(env, monkeypatch)
    publish(root, [export()])
    delays = []

    def wait(seconds):
        delays.append(seconds)
        with pytest.raises(r.Rejected, match="already_running"):
            schedule.run(config, True, None, r.sync)
        if len(delays) == 2:
            publish(root, [export(), export("14:00")], 2)

    monkeypatch.setattr(schedule.time, "sleep", wait)
    for _ in range(2):
        assert schedule.run(config, True, None, r.sync) == 0
    assert delays == [300, 900]
    assert len(rows(db)) == 2
    assert "due_verified" in capsys.readouterr().out


def test_scheduled_offline_revoke(env, monkeypatch, capsys):
    root, config, db = env
    schedule, _, cfg = scheduled(env, monkeypatch)
    delays = []

    def offline(*args, **kwargs):
        raise requests.ConnectionError("secret-not-for-logs")

    monkeypatch.setattr(schedule.time, "sleep", delays.append)
    assert schedule.run(config, True, None, offline) == 2
    assert delays == [300, 900]
    assert "secret-not-for-logs" not in capsys.readouterr().out
    monkeypatch.setattr(schedule.time, "sleep", lambda _: config.write_text(
        json.dumps(dict(cfg, allow_import=False))))
    with pytest.raises(r.Rejected, match="schedule_changed"):
        schedule.run(config, True, None, offline)
    assert not db.exists()


def test_scheduled_missing_today(env, monkeypatch):
    root, config, db = env
    schedule, _, _ = scheduled(env, monkeypatch)
    day = "2025-01-01"
    publish(root, [export(day=day), export("14:00", day=day)], day=day)
    delays = []
    monkeypatch.setattr(schedule.time, "sleep", delays.append)
    assert schedule.run(config, True, None, r.sync) == 1
    assert delays == [300, 900] and len(rows(db)) == 2


def test_scheduled_apply_subprocess(env, monkeypatch):
    from datetime import datetime, timedelta
    from api.schemas.briefings import SGT

    root, config, db = env
    scheduled(env, monkeypatch)
    today = datetime.now(SGT).date()
    for day in (today - timedelta(days=1), today):
        stamp = day.isoformat() + "T00:00:00+08:00"
        publish(root, [dict(export(slot, day=day.isoformat()), event_at=stamp,
                            acquired_at=stamp, published_at=stamp) for slot in r.SLOTS],
                day=day.isoformat())
    cmd = [sys.executable, "-m", "briefing_sync", config, "--scheduled", "--apply"]
    for _ in range(2):
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        assert result.returncode == 0 and "due_verified" in result.stdout
        assert len(rows(db)) == 4
