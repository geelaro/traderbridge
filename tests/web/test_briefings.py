import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.main import create_app, get_cache

HOST = "http://127.0.0.1:8000"
URL = "/api/v1/research/briefings"
OWNER = ("owner", "test-briefings-owner")
READER = ("reader", "test-briefings-reader")
DAY = "2026-01-05"
MORNING = dict(day=DAY, slot="08:00", event_at="2026-01-04T18:00:00-05:00",
               acquired_at="2026-01-05T00:01:00Z", source="授权来源 A", content="晨报\r\n原文\n")
NOON = dict(MORNING, slot="14:00", acquired_at="2026-01-05T14:00:00+08:00")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", OWNER[1])
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
    monkeypatch.setenv("TRADERBRIDGE_DAILY_ARCHIVE", "0")
    app = create_app()
    path = tmp_path / "briefings.db"
    app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=path)
    with TestClient(app, base_url=HOST, headers={"Origin": HOST, "X-TraderBridge-Action": "confirm"}) as c:
        c.auth = OWNER
        c.path = path
        yield c


def preview(c, item):
    response = c.post(URL + "/preview", json=item)
    assert response.status_code == 200, response.text
    return response.json()


def confirm(c, p, code=200):
    response = c.post(URL + "/confirm", json={"token": p["token"]})
    assert response.status_code == code, response.text
    return response.json()


def read(c, slot="08:00", version=1):
    return c.get(URL + "/edition", params=dict(day=DAY, slot=slot, version=version))


def test_versions_and_duplicates(client):
    c = client
    assert not c.get(URL, params=dict(day=DAY)).json()["rows"]
    assert read(c).status_code == 404
    p = preview(c, MORNING)
    same = preview(c, MORNING)
    assert not c.path.exists()
    assert confirm(c, p)["version"] == 1
    confirm(c, p, 409)
    assert confirm(c, same)["duplicate"]
    v1 = read(c).json()
    assert v1["content"] == MORNING["content"]
    assert v1["source"] == MORNING["source"] and v1["imported_at"]
    assert v1["event_at"] == MORNING["event_at"]
    assert v1["acquired_at"] == "2026-01-05T08:01:00+08:00"
    revision = preview(c, dict(MORNING, content="修订版"))
    other = preview(c, dict(MORNING, content="并发修改"))
    assert confirm(c, revision)["version"] == 2
    confirm(c, other, 409)
    old = preview(c, dict(MORNING, source="转发", content="\ufeff晨报\n原文  "))
    assert old["duplicate"] and old["token"] is None and old["version"] == 1
    assert read(c).json() == v1 and read(c, version=2).json()["content"] == "修订版"
    assert confirm(c, preview(c, NOON))["baseline"] == 2
    result = c.get(URL, params={"day": DAY})
    assert "no-store" in result.headers["Cache-Control"]
    assert [r["version"] for r in result.json()["rows"]] == [2, 1, 1]
    assert all("content" not in row for row in result.json()["rows"])
    assert not preview(c, dict(MORNING, day="2026-01-04"))["duplicate"]
    with closing(sqlite3.connect(c.path)) as db:
        assert db.execute("SELECT count(*) FROM research_briefings").fetchone()[0] == 3


def test_frozen_baseline_and_late_correction(client):
    c = client
    assert confirm(c, preview(c, NOON))["baseline"] is None
    pending = preview(c, dict(NOON, content="午间修订"))
    confirm(c, preview(c, MORNING))
    confirm(c, pending, 409)
    late = dict(MORNING, content="15点修订", acquired_at="2026-01-05T15:00:00+08:00")
    confirm(c, preview(c, late))
    assert confirm(c, preview(c, dict(NOON, content="午间修订")))["baseline"] == 1
    assert read(c, "14:00").json()["baseline"] is None
    assert read(c, "14:00", 2).json()["baseline"] == 1


def test_validation_and_permissions(client):
    c = client
    assert not c.get(URL, params=dict(day=DAY), auth=READER).json()["can_import"]
    assert c.post(URL+"/preview", json=MORNING, auth=READER).status_code == 403
    assert c.post(URL+"/preview", json=MORNING, headers={"Origin": "https://other.invalid"}).status_code == 403
    for changes in [dict(slot="13:00"), dict(source=" "), dict(content="\n"),
                    dict(event_at="2026-01-05T10:00"), dict(acquired_at="2025-01-04T00:00Z"),
                    dict(acquired_at="2099-01-05T10:00Z"), dict(day="2026-01-06"),
                    dict(content="x"*200001), dict(version=1)]:
        assert c.post(URL+"/preview", json=dict(MORNING, **changes)).status_code == 422
    assert not c.path.exists()


def test_offline_delivery_restart_and_correction(client):
    from concurrent.futures import ThreadPoolExecutor
    from data.briefings import reserve_delivery, resolve_delivery

    c = client
    confirm(c, preview(c, MORNING))
    args = (c.path, DAY, "08:00")
    with ThreadPoolExecutor(max_workers=2) as workers:
        replies = list(workers.map(lambda _: reserve_delivery(*args, 1, "fixture"), range(2)))
    assert sum(r["reserved"] for r in replies) == 1
    assert all(r["status"] == "unknown" and r["attempt"] == 1 for r in replies)
    confirm(c, preview(c, dict(MORNING, content="更正样例")))
    assert reserve_delivery(*args, 2, "fixture") == dict(attempt=1, version=1, status="unknown", reserved=False)
    assert resolve_delivery(c.path, 1, "delivered", "test-1")
    assert not resolve_delivery(c.path, 1, "delivered", "test-1")
    with pytest.raises(ValueError):
        resolve_delivery(c.path, 1, "not_delivered", "conflict")
    with pytest.raises(ValueError):
        reserve_delivery(*args, 1, "fixture")
    assert reserve_delivery(*args, 2, "fixture")["reserved"]
    assert resolve_delivery(c.path, 2, "not_delivered", "rejected")
    retry = reserve_delivery(*args, 2, "fixture")
    assert retry["attempt"] == 3 and retry["reserved"]
    with pytest.raises(ValueError):
        resolve_delivery(c.path, 3, "delivered", "test-1")
    assert resolve_delivery(c.path, 3, "delivered", "test-2")
    assert not reserve_delivery(*args, 2, "fixture")["reserved"]
    confirm(c, preview(c, NOON))
    assert reserve_delivery(c.path, DAY, "14:00", 1, "fixture")["reserved"]
