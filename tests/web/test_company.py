"""Company evidence must respect actual release cutoffs and exact US close dates."""
from contextlib import closing
from datetime import datetime
import sqlite3
import sys

import pytest

from api.services import evidence
from .test_briefings import client, READER
from .test_coverage_board import save
from .test_research_evidence import FACT, URL

REPORT = "/api/v1/research/company"
ASSET = FACT["asset_id"]
DAY = "2026-05-01"
RELEASE = "2026-01-06T05:01:00+08:00"  # Jan 5, 16:01 in New York.


def observation(section, when, value=None, period="2025 Q4", **extra):
    obs = dict(kind="company", event_key=period, section=section)
    if value is not None:
        obs.update(value=value, basis="GAAP")
    category = {"forecast": "consensus", "thesis": "judgment"}.get(section, "fact")
    return dict(FACT, category=category, statement="测试 "+section, observation=obs, published_at=when,
                event_at=when, acquired_at=when, **extra)


def seed(c, path, monkeypatch):
    def clock(when):
        monkeypatch.setattr(evidence, "_now", lambda: datetime.fromisoformat(when))
    early = "2026-01-05T22:00:00+08:00"
    clock(early)
    forecast = observation("forecast", early, "2")
    original = save(c, forecast)
    save(c, observation("valuation", early, "20", period="2025 Q3"))
    clock(RELEASE)
    save(c, observation("earnings", RELEASE, "2.5"))
    for section in ("filing", "guidance", "thesis"):
        save(c, observation(section, RELEASE))
    save(c, observation("valuation", RELEASE, "25"))
    clock("2026-01-07T09:00:00+08:00")
    # Revising the forecast after the release must not change the surprise.
    save(c, dict(forecast, observation=dict(forecast["observation"], value="3"), reason="测试更正"),
         id=original["id"], previous=1)
    clock(DAY+"T12:00:00+08:00")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
        for day, stock, index in [("2026-01-05",100,200), ("2026-01-12",110,210),
                                  ("2026-02-03",120,None), ("2026-02-04",121,215),
                                  ("2026-04-01",90,200)]:
            db.executemany("INSERT INTO ohlcv_daily VALUES (?,?,?,?)",
                           [("GOOGL",day,stock,"测试"),("SPY",day,index,"测试")])


def get(c, **params):
    r = c.get(REPORT, params={"day":DAY, "asset_id":ASSET} | params, auth=READER)
    assert r.status_code == 200, r.text
    assert "no-store" in r.headers["cache-control"] and not r.json()["can_edit"]
    return r.json()


def test_company_windows(client, monkeypatch):
    pytest.importorskip("pios_core")
    seed(client, client.path, monkeypatch)
    row = get(client)
    assert all(row["sections"].values())
    assert row["gaps"][0]["expected"]["version"] == 1
    assert row["gaps"][0]["gap"] == "0.500000"
    assert row["valuation"]["growth_pct"] == 10 and row["valuation"]["rank_pct"] == "100.0000"
    assert row["reaction"]["start"] == "2026-01-05"
    short, medium, long = row["reaction"]["windows"]
    assert short["gap_pp"] == "5.0000" and short["end"] == "2026-01-12"
    assert medium["issue"] == "缺少起止收盘价" and medium["end"] == "2026-02-03"
    assert long["gap_pp"] == "-10.0000", long
    assert get(client, benchmark="QQQ")["reaction"]["windows"][0]["issue"]
    assert not get(client, day="2026-01-06", minute="05:00")["gaps"]
    assert get(client, day="2026-01-06")["reaction"]["windows"][0]["issue"] == "未到期"
    assert get(client, period="2025 Q3")["valuation"]["rank_pct"] is None
    assert not client.get("/api/v1/research/coverage", params=dict(day=DAY)).json()["calendar"]


def test_company_missing_and_guardrails(client, monkeypatch):
    assert get(client)["periods"] == [] and not client.path.exists()
    item = observation("earnings", RELEASE, "-0.2")
    for bad in [dict(item, asset_id="benchmark:SPY"), dict(item, category="consensus"),
                dict(item, observation=dict(item["observation"], section="valuation"))]:
        assert client.post(URL+"/preview", json={"item":bad}).status_code == 422
    assert client.post(URL+"/preview", json={"item":item}, auth=READER).status_code == 403
    save(client, item)
    save(client, observation("forecast", RELEASE, "-0.1"))
    monkeypatch.setitem(sys.modules, "pios_core", None)
    row = get(client, day="2099-01-01")
    assert row["engine"] is None and row["gaps"][0]["expected"] is None
    assert row["reaction"]["stock"] is None


def test_later_usable_release_does_not_move_cutoff(client, monkeypatch):
    c = client
    now = RELEASE
    monkeypatch.setattr(evidence, "_now", lambda: datetime.fromisoformat(now))
    save(c, observation("earnings", RELEASE, "1.5", reliability="unverified"))
    now = "2026-01-06T05:30:00+08:00"
    save(c, observation("forecast", now, "2"))
    now = "2026-01-07T06:00:00+08:00"
    update = observation("earnings", now, "1.8")
    update["observation"]["edition"] = 2
    save(c, update)
    row = get(c)
    assert row["gaps"][0]["expected"] is None
    assert row["reaction"]["start"] == "2026-01-05"
