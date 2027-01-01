"""Only synthetic messages. The archive never supplies a research baseline."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from api.main import create_app, get_cache
from api.schemas.briefing_sync import Export
from briefing_sync import receiver as r
from data.briefing_captures import history
from .test_briefing_sync import DAY, env, export, publish, rows, github_client, mock_repository

FIXTURE = Path(__file__).parents[2] / "docs/pios/examples"


def capture(day=DAY, slot="08:00", version=None):
    item = export(slot, day=day)
    missing = {"event_at": "原消息未注明截止时间", "fact_sources": "原生引用未解析"}
    if not version:
        missing["source_version"] = "未注明版本"
    if slot == "14:00":
        missing["baseline"] = "没有精确晨报引用"
        for key in ("baseline_source_version", "baseline_source_id", "baseline_sha256"):
            del item[key]
    return dict(item, schema_version="archive-1", status="archived_unverified", capture_version=1,
                event_at=None, source_version=version, baseline=None, fact_sources=None, missing=missing,
                raw_sha256=sha256(item["content"].encode()).hexdigest())


def write(root, items, revision=1):
    day = items[0]["day"]
    folder = root / "archive" / day
    folder.mkdir(parents=True, exist_ok=True)
    doc = dict(day=day, schema_version="archive-1")
    for slot in r.SLOTS:
        hashes = []
        for item in items:
            if item["slot"] == slot:
                path = folder / f"{slot.replace(':','')}-capture-v{item['capture_version']}.json"
                raw = json.dumps(item, ensure_ascii=False, indent=2).encode() + b"\n"
                path.write_bytes(raw)
                hashes.append(sha256(raw).hexdigest())
        doc[slot] = hashes or "not_generated"
    (folder / f"manifest-v{revision}.json").write_bytes(json.dumps(doc, indent=2).encode()+b"\n")


def enable(config, **kwargs):
    cfg = dict(json.loads(config.read_text()), allow_import=False, allow_archive=True)
    cfg.update(kwargs)
    config.write_text(json.dumps(cfg))


def test_five_cli_and_reader(env):
    root, config, db = env
    enable(config)
    items = []
    for day in ("2025-01-01", DAY, "2025-01-03"):
        batch = [capture(day, s, 1 if day == DAY else None)
                 for s in (r.SLOTS if day != "2025-01-03" else r.SLOTS[:1])]
        items.extend(batch)
        write(root, batch)
    for item in items:
        with pytest.raises(ValueError):
            Export.model_validate(item)
    for f in (root / "archive").rglob("*.json"):
        assert f.read_bytes() == (FIXTURE / f.relative_to(root)).read_bytes()
    cmd = [sys.executable, "-m", "briefing_sync", str(config)]
    dry = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert dry.stdout.count("pending_import") == 5 and not db.exists()
    for expected in ("archived_unverified", "duplicate"):
        result = subprocess.run(cmd + ["--apply"], capture_output=True, text=True, check=True)
        assert result.stdout.count(expected) == 5
        assert "example.org" not in result.stdout
    assert rows(db) == []
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM briefing_captures").fetchone()[0] == 5
    app = create_app()
    app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=db)
    with TestClient(app, base_url=r.HOST) as client:
        client.auth = ("reader", os.environ["TRADERBRIDGE_READER_PASSWORD"])
        path = "/api/v1/research/briefings"
        for item in items:
            found = client.get(path+"/archive", params={"day":item["day"]}).json()
            row = next(x for x in found if x["slot"] == item["slot"])
            assert all(row[k] == v for k, v in item.items())
            assert row["research_version"] is None
        assert client.get(path, params={"day":DAY}).json()["rows"] == []
        assert client.post(path+"/archive", json={}).status_code == 403


def test_noon_first_and_later_research(env):
    root, config, db = env
    enable(config)
    noon = capture(slot="14:00")
    write(root, [noon])
    assert r.sync(config, True, None) == 0
    write(root, [capture(), noon], 2)
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(lambda _: r.sync(config, True, None), range(2))) == [0, 0]
    before = history(db, DAY)
    assert len(before) == 2 and not rows(db)
    enable(config, allow_import=True, allow_archive=False)
    publish(root, [export("14:00")])
    assert r.sync(config, True, None) == 1 and not rows(db)
    publish(root, [export(), export("14:00")], 2)
    assert r.sync(config, True, None) == 0
    assert history(db, DAY) == [dict(item, research_version=1) for item in before]
    assert rows(db)[1][-1] == 1


def test_archive_revocation_and_reader(env, monkeypatch):
    root, config, db = env
    enable(config)
    write(root, [capture()])
    with r.local_client(db, lambda: None) as client:
        client.app.state.capture_only = True
        client.auth = ("reader", os.environ["TRADERBRIDGE_READER_PASSWORD"])
        assert client.post("/capture/preview", json=json.dumps(capture())).status_code == 403
    original = r.post

    def revoke(*args):
        response = original(*args)
        if args[1] == "/capture/preview":
            enable(config, allow_archive=False)
        return response

    monkeypatch.setattr(r, "post", revoke)
    with pytest.raises(r.Rejected, match="disabled"):
        r.sync(config, True, None)
    assert not db.exists()


def test_archive_conflict_and_revision(env, capsys):
    root, config, db = env
    enable(config)
    item = capture(version=1)
    write(root, [item])
    assert r.sync(config, True, None) == 0
    again = dict(item, capture_version=2)
    write(root, [item, again], 2)
    assert r.sync(config, True, None) == 0 and len(history(db, DAY)) == 1
    changed = dict(item, capture_version=3, source_version=2, content="修订", original_bytes=6,
                   content_sha256=sha256("修订".encode()).hexdigest(), raw_sha256=sha256("修订".encode()).hexdigest())
    write(root, [item, again, changed], 3)
    assert r.sync(config, True, None) == 0 and len(history(db, DAY)) == 2
    write(root, [item, again, dict(changed, message_id="other")], 3)
    assert r.sync(config, True, None) == 1
    assert "source_conflict" in capsys.readouterr().out and len(history(db, DAY)) == 2


@pytest.mark.parametrize("bad", [dict(original_bytes=1),dict(raw_sha256="0"*64),dict(complete=False),
    dict(missing={}),dict(source="https://chatgpt.com/c/unapproved"),dict(acquired_at="2099-01-01T00:00:00Z"),
    dict(content_sha256="1"*64),dict(published_at=None),dict(message_id="")])
def test_invalid_archive(env, bad):
    root, config, db = env
    enable(config)
    write(root, [dict(capture(), **bad)])
    assert r.sync(config, True, None) == 1 and not db.exists()


def test_private_snapshot(env, monkeypatch):
    root, config, db = env
    enable(config)
    write(root, [capture()])
    fetched = []
    transport = mock_repository(root, config, monkeypatch, fetched)
    with github_client(transport) as client:
        assert r.sync(config, True, client) == 0
    assert len(fetched) == 2 and history(db, DAY)[0]["status"] == "archived_unverified"


def test_archive_only_scheduler(env, monkeypatch):
    from .test_briefing_sync import scheduled
    root, config, db = env
    schedule, _, _ = scheduled(env, monkeypatch)
    enable(config)
    write(root, [capture(), capture(slot="14:00")])
    publish(root, [export(), export("14:00")])
    monkeypatch.setattr(schedule.time, "sleep", lambda _: pytest.fail("unexpected retry"))
    assert schedule.run(config, True, None, r.sync) == 0
    assert len(history(db, DAY)) == 2 and not rows(db)


def test_mixed_pending_and_disabled_archive(env):
    root, config, db = env
    enable(config, allow_import=True)
    write(root, [capture()])
    publish(root, [])
    assert r.sync(config, True, None) == 1
    assert len(history(db, DAY)) == 1 and not rows(db)
    write(root, [capture(), capture(slot="14:00")], 2)
    enable(config, allow_import=True, allow_archive=False)
    publish(root, [export(), export("14:00")], 2)
    assert r.sync(config, True, None) == 0
    assert len(history(db, DAY)) == 1 and len(rows(db)) == 2


def test_invalid_file_hash_and_source_collision(env):
    root, config, db = env
    enable(config)
    item = capture()
    write(root, [item])
    name = root / "archive" / DAY / "0800-capture-v1.json"
    name.write_bytes(name.read_bytes()+b" ")
    assert r.sync(config, True, None) == 1 and not db.exists()
    write(root, [item])
    assert r.sync(config, True, None) == 0
    changed = dict(item, capture_version=2, content="edit", original_bytes=4,
                   content_sha256=sha256(b"edit").hexdigest(), raw_sha256=sha256(b"edit").hexdigest())
    write(root, [item, changed], 2)
    assert r.sync(config, True, None) == 1
    assert len(history(db, DAY)) == 1


def test_missing_links_are_not_research_evidence(env):
    root, config, db = env
    enable(config)
    text = "未解析引用 <script>alert(1)</script> citeref\r\n"
    item = dict(capture(), content=text, original_bytes=len(text.encode()),
                raw_sha256=sha256(text.encode()).hexdigest())
    from data.briefing_content import content_digest
    item["content_sha256"] = content_digest(text)
    write(root, [item])
    assert r.sync(config, True, None) == 0
    assert history(db, DAY)[0]["content"] == text and not rows(db)


def test_settings_do_not_infer_write_permission():
    from api.schemas.briefing_settings import Action
    from briefing_sync.runtime import may_write
    body = Action(action="save", revision="")
    assert not may_write(body.model_dump())
    assert not Action(action="save", revision="", allow_archive=True).allow_import


def test_mismatched_publication_cannot_link(env):
    root, config, db = env
    enable(config, allow_import=True)
    write(root, [dict(capture(), published_at=DAY+"T08:01:00+08:00")])
    publish(root, [export(), export("14:00")])
    assert r.sync(config, True, None) == 0
    assert history(db, DAY)[0]["research_version"] is None


def test_archive_backend_lifespan(env, monkeypatch):
    from threading import Event
    from .test_briefing_backend import configure
    from briefing_sync import schedule

    root, config, db = env
    configure(env, monkeypatch)
    enable(config)
    write(root, [capture(), capture(slot="14:00")])
    finished = Event()
    original = schedule.run
    codes = []

    def observe(*args, **kwargs):
        codes.append(original(*args, **kwargs))
        finished.set()
        return codes[-1]

    monkeypatch.setattr(schedule, "run", observe)
    with TestClient(create_app()):
        assert finished.wait(6)
        assert codes == [0] and not rows(db)
        assert len(history(db, DAY)) == 2
