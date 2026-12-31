from contextlib import closing
from datetime import datetime
from decimal import Decimal
import sqlite3

import exchange_calendars as xcals
import pytest

from api.services import studies
from data import strategy_studies
from .test_briefings import client, READER

URL = "/api/v1/research/studies"
PROFILE = dict(kind="strategy", family="surprise", name="财报反应", universe=["GOOGL"], benchmark="SPY",
               hypothesis="预期差后延续", mechanism="信息扩散", horizon="20 日", entry="收盘确认",
               exit="到期", sample="全部首发", costs="毛收益", regime="常规交易", invalidation="预期差消失")
EVENT = dict(kind="event", strategy_version=1, symbol="GOOGL", event_key="FY25 Q2", category="财报",
             source="测试公告", evidence="原始摘要", consensus="100", initial="102", outcome="untraded",
             published_at="2025-07-03T17:01:00Z", acquired_at="2025-07-03T17:02:00Z")


def save(c, item, **extra):
    result = c.post(URL+"/preview", json=dict(item=item, **extra))
    assert result.status_code == 200, result.text
    response = c.post(URL+"/confirm", json={"token": result.json()["token"]})
    assert response.status_code == 200, response.text
    return response.json()


def prices(path):
    dates = xcals.get_calendar("XNYS").schedule.loc["2025-07-07":].head(61).index
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
        db.executemany("INSERT INTO ohlcv_daily VALUES (?,?,?,'test')",
                       [(s, d.date().isoformat(), base+i) for s, base in [("GOOGL", 100), ("SPY", 200)]
                        for i, d in enumerate(dates)])
    return dates


def test_study_replay_versions_and_overlap(client, monkeypatch):
    c = client
    now = "2025-07-03T23:00:00+08:00"
    monkeypatch.setattr(studies, "_now", lambda: datetime.fromisoformat(now))
    def read(day, **params):
        response = c.get(URL, params=dict(day=day, **params))
        assert "no-store" in response.headers["Cache-Control"]
        return response.json()["profiles"]

    assert not read("2025-07-03") and not c.path.exists()
    assert c.post(URL+"/preview", json=dict(item=PROFILE), auth=READER).status_code == 403
    assert c.post(URL+"/preview", json=dict(item=PROFILE), headers={"Origin":""}).status_code == 403
    key = save(c, PROFILE)["id"]
    event = dict(EVENT, strategy=key)
    assert c.post(URL+"/preview", json=dict(item=event)).status_code == 422
    now = "2025-07-04T01:05:00+08:00"
    record = save(c, event)
    assert not read("2025-07-04", minute="00:59")[0]["events"]
    assert not read("2025-07-04", minute="01:04")[0]["events"]
    first = read("2025-07-04")[0]["events"][0]
    assert first["start"] == "2025-07-07" and first["tradable"].startswith("2025-07-07T21:30")
    assert all(w["issue"] == "未到期" for w in first["windows"])
    assert c.post(URL+"/preview", json=dict(item=dict(event, event_key="fy25q2", source="转载"))).status_code == 409
    now = "2025-07-09T10:00:00+08:00"
    change = dict(id=record["id"], previous=1, reason="更正")
    assert c.post(URL+"/preview", json=dict(item=dict(event, consensus="105"), **change)).status_code == 409
    save(c, dict(event, revision="104", outcome="failure"), **change)
    save(c, dict(event, event_key="FY25 Guidance", outcome="abandoned"))
    assert not read("2025-07-08")[0]["events"][0]["item"]["revision"]
    assert all(r["overlap"] for r in read("2025-07-09")[0]["events"])
    save(c, dict(PROFILE, benchmark="QQQ"), previous=1, id=key, reason="新基准")
    old = next(p for p in read("2025-07-09") if p["version"] == 1)
    corrected = next(r for r in old["events"] if r["version"] == 2)
    assert corrected["benchmark"] == "SPY" and corrected["history"][0]["item"]["initial"] == "102"
    assert [r["version"] for r in strategy_studies.read(c.path, now, latest_for=key)] == [2]
    earlier = strategy_studies.read(c.path, "2025-07-09T01:59:59.999999Z", latest_for=key)
    assert [(r["id"], r["version"]) for r in earlier] == [(key, 1)]
    assert len(strategy_studies.read(c.path, now)) == 5
    assert len(strategy_studies.read(c.path, "2025-07-09T02:00:00Z")) == 5
    assert len(strategy_studies.read(c.path, "2025-07-09T01:59:59.999999Z")) == 2


def test_study_fixed_prices_and_conflict(client, monkeypatch):
    pytest.importorskip("pios_core")
    c = client
    monkeypatch.setattr(studies, "_now", lambda: datetime.fromisoformat("2026-01-05T10:00:00+08:00"))
    profile = save(c, PROFILE)
    event = dict(EVENT, strategy=profile["id"])
    tokens = [c.post(URL+"/preview", json=dict(item=event)).json()["token"] for _ in range(2)]
    for token, code in zip([*tokens, tokens[0]], [200, 409, 409]):
        assert c.post(URL+"/confirm", json=dict(token=token)).status_code == code
    dates = prices(c.path)
    def report():
        return c.get(URL, params=dict(day="2026-01-05")).json()["profiles"][0]
    windows = report()["events"][0]["windows"]
    for w, n in zip(windows, (1,5,20,60), strict=True):
        assert w["end"] == dates[n].date().isoformat()
        assert Decimal(w["stock_pct"]) == n
        assert Decimal(w["benchmark_pct"]) == Decimal(n)/2
        assert Decimal(w["gap_pp"]) == Decimal(n)/2
    with closing(sqlite3.connect(c.path)) as db, db:
        db.execute("DELETE FROM ohlcv_daily WHERE symbol='SPY' AND date=?", (windows[1]["end"],))
    result = report()
    assert result["summary"][1]["valid"] == 0
    assert result["events"][0]["windows"][1]["issue"] == "缺价"
    assert result["events"][0]["windows"][2] == windows[2]


def test_uncovered_and_late_acquisition(client, monkeypatch):
    c = client
    monkeypatch.setattr(studies, "_now", lambda: datetime.fromisoformat("2026-01-05T10:00:00+08:00"))
    key = save(c, dict(PROFILE, family="trend"))["id"]
    event = dict(EVENT, strategy=key)
    save(c, dict(event, event_key="old", published_at="1990-01-01T12:00:00Z", acquired_at="1990-01-01T12:00:00Z"))
    save(c, dict(event, acquired_at="2025-07-07T20:00:00Z"))
    board = c.get(URL, params=dict(day="2026-01-05"), auth=READER).json()
    assert not board["can_edit"]
    events = {r["item"]["event_key"]: r for r in board["profiles"][0]["events"]}
    assert all(w["issue"] == "未覆盖" for w in events["old"]["windows"])
    assert events["FY25 Q2"]["start"] == "2025-07-08"
    assert all(w["issue"] == "缺价" for w in events["FY25 Q2"]["windows"])


@pytest.mark.parametrize("family,lookback", [("trend", 60), ("relative", 20)])
def test_baseline_precedes_release(client, monkeypatch, family, lookback):
    pytest.importorskip("pios_core")
    c = client
    monkeypatch.setattr(studies, "_now", lambda: datetime.fromisoformat("2026-01-05T10:00:00+08:00"))
    key = save(c, dict(PROFILE, family=family))["id"]
    save(c, dict(EVENT, strategy=key, acquired_at="2025-07-08T10:00:00Z"))
    prices(c.path)
    sessions = xcals.get_calendar("XNYS").schedule.loc[:"2025-07-03"].index
    start = sessions[-lookback-1].date().isoformat()
    with closing(sqlite3.connect(c.path)) as db, db:
        db.executemany("INSERT INTO ohlcv_daily VALUES (?,?,?,'test')",
                       [("GOOGL", start, 100), ("GOOGL", "2025-07-03", 110),
                        ("SPY", start, 200), ("SPY", "2025-07-03", 210)])
    row = c.get(URL, params=dict(day="2026-01-05")).json()["profiles"][0]["events"][0]
    b = row["baseline"]
    assert b["start"] == start and b["end"] == "2025-07-03" and row["start"] == "2025-07-08"
    assert b["stock_pct"] == "10.0000"
    if family == "relative":
        assert b["gap_pp"] == "5.0000"
    else:
        assert "gap_pp" not in b


def test_restart_keeps_original_and_corrected_event(client, monkeypatch):
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from api.main import create_app, get_cache
    from .test_briefings import HOST, OWNER

    monkeypatch.setattr(studies, "_now", lambda: datetime.fromisoformat("2026-01-05T10:00:00+08:00"))
    key = save(client, PROFILE)["id"]
    event = dict(EVENT, strategy=key)
    first = save(client, event)
    save(client, dict(event, revision="103", outcome="success"), id=first["id"], previous=1, reason="修订")
    app = create_app()
    app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=client.path)
    with TestClient(app, base_url=HOST) as restarted:
        report = restarted.get(URL, params=dict(day="2026-01-05"), auth=OWNER).json()
    row, = report["profiles"][0]["events"]
    assert row["version"] == 2 and row["item"]["revision"] == "103"
    assert row["history"][0]["item"]["revision"] is None
    assert row["history"][0]["item"]["consensus"] == "100"
