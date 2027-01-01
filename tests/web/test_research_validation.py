"""P04 Web: the dashboard exposes only the frozen research projection."""
import sqlite3
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from analysis.pios_validation import gate
from api.main import app
from data import pios_validation_runs as runs, pios_validation_snapshot as snap

URL = "/api/v1/research/r18"


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(snap, "BASE", tmp_path)
    monkeypatch.delenv("TRADERBRIDGE_R18_RUN", raising=False)
    return tmp_path / "review/final/r18.db"


def meta():
    return dict(protocol=snap.HASH, rules=snap.RULES, snapshot="a"*64, core="0.29.0",
                schema=1, api=1, level="L0", private="DO_NOT_RETURN")


def fixture():
    def day(i):
        return (date(2026, 12, 28) - timedelta(days=1260-i)).isoformat()

    gates, points, metrics = {}, [], []
    periods = {"OOS": (631, 1260), "locked": (1009, 1260)}
    periods.update({f"F{i}": (505+126*i, 630+126*i) for i in range(1, 6)})
    for side in ("U", "L"):
        gates[side] = gate({"complete": False})
        gates[side]["checks"]["complete"]["reason"] = "PRICE_ONLY,DIVIDENDS_UNKNOWN,SYNTHETIC"
        for arm in ("C1.P0", "C1.B0", "C1.B1", "C1.B2", "C1.B3", "C1.B4", "C1.B5p", "C1.B6",
                    "C0.P0", "C2.P0", "C3.P0", "C4.P0"):
            name = side+"."+arm
            if arm in ("C1.P0", "C1.B0", "C1.B2"):
                points.extend(dict(index=i, name=name, day=day(i), nav=123456789001,
                                   exposure=1 if side == "U" else 1.2) for i in range(631, 1261))
            for period, (a, b) in periods.items():
                metrics.append(dict(name=name, period=period, first=day(a), last=day(b), n=b-a+1,
                                    cagr=.05, cumulative=.1, mdd=.01, sharpe=None, vol=.2,
                                    annual_turnover=.51, trades=3, completed=1, net_cost=-1, finance=0, interest=1))
    return "test", points, [], metrics, gates


def test_P04_get_is_read_only_and_separates_scenarios(store):
    key = runs.execute(store, meta(), fixture)
    client = TestClient(app)
    before = store.read_bytes()
    response = client.get(URL)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.content == client.get(URL).content and "DO_NOT_RETURN" not in response.text
    report = response.json()
    assert report["run_id"] == key and report["side"] == "U" and report["level"] == "L0"
    data = report["results"]
    assert data["evidence"] == "DATA_INSUFFICIENT" and data["monitor"] is None
    assert len(data["checks"]) == 25 and data["checks"]["complete"]["passed"] is False
    assert set(data["paths"]) == {"P0", "B0", "B2"}
    assert len(data["paths"]["P0"]) == 630 and data["paths"]["P0"][0]["nav"] == "123456.789001"
    assert data["paths"]["P0"][0]["exposure"] == 1
    assert data["metrics"]["C1.P0"]["locked"]["n"] == 252
    assert "C1.B5" not in data["metrics"] and "C1.B5p" in data["metrics"]
    assert data["metrics"]["C2.P0"]["F5"]["sharpe"] is None
    assert data["metrics"]["C1.B0"]["OOS"]["net_cost"] == "-0.000001"
    assert client.get(URL+"?side=L").json()["results"]["paths"]["P0"][0]["exposure"] == 1.2
    assert client.get(URL+"?side=other").status_code == 422
    assert client.post(URL).status_code == 405
    assert store.read_bytes() == before


def test_absence_failure_and_no_path_input(store, monkeypatch):
    client = TestClient(app)
    assert client.get(URL+"?path=other.db").json() is None
    assert not store.parent.exists()
    def blocked():
        raise ValueError("incomplete calendar")
    with pytest.raises(ValueError):
        runs.execute(store, meta(), blocked)
    report = client.get(URL).json()
    assert report["state"] == "BLOCKED" and report["results"] is None
    monkeypatch.setenv("TRADERBRIDGE_R18_RUN", "../private")
    assert client.get(URL).status_code == 503


def test_monitor_projection_and_incomplete_run(store):
    runs.execute(store, meta(), fixture)
    client = TestClient(app)
    with sqlite3.connect(store) as db:
        db.execute("INSERT INTO status_events(request,input,result) VALUES (?,?,?)",
                   ("evt", snap.encode({"side":"L","rows":["DO_NOT_RETURN"]}),
                    snap.encode(dict(state="REVIEW_REQUIRED", level="L0", coverage=63,
                                     windows={"63":dict(n=63,sharpe0=None,sharpe2=.2,mdd=.1,excess=0,trades=4)}))))
    response = client.get(URL)
    monitor = response.json()["results"]["monitor"]
    assert monitor["side"] == "L" and monitor["windows"]["63"]["trades"] == 4
    assert "DO_NOT_RETURN" not in response.text
    with sqlite3.connect(store) as db:
        db.execute("DELETE FROM observations WHERE i=710 AND name='U.C1.B2'")
    assert client.get(URL).status_code == 503
    with sqlite3.connect(store) as db:
        db.execute("PRAGMA application_id=0")
    assert client.get(URL+"?side=L").status_code == 503


def test_watch_status_is_read_only_and_bound_to_run(store):
    key = runs.execute(store, meta(), fixture)
    client = TestClient(app)
    watch = store.parent / "watch.json"
    receipt = dict(run_id=key, checked_at="2027-01-04T22:00:00Z", collecting=True,
                   monitor="WAITING_INPUT", session="2027-01-04", expected=2, complete=1,
                   pairs=0, gaps=["2027-01-04"], feeds={"VIX":"TIMELY","SPY":"PENDING"},
                   head="DO_NOT_RETURN")
    watch.write_bytes(snap.encode(receipt))
    response = client.get(URL)
    assert response.json()["watch"]["pairs"] == 0 and "DO_NOT_RETURN" not in response.text
    assert watch.read_bytes() == snap.encode(receipt)
    assert response.json()["watch"]["gap_details"] == []
    missing = dict(status="PENDING", last_status="STALE", last_attempt="2027-01-04T21:10:00Z",
                   receipt="DO_NOT_RETURN")
    receipt["gap_details"] = [dict(day="2027-01-04", deadline="2027-01-05T14:30:00Z", missing={"SPY": missing})]
    watch.write_bytes(snap.encode(receipt))
    response = client.get(URL)
    assert response.json()["watch"]["gap_details"][0]["missing"]["SPY"]["last_status"] == "STALE"
    assert "DO_NOT_RETURN" not in response.text
    watch.write_bytes(snap.encode(dict(receipt, run_id="wrong")))
    body = client.get(URL).json()
    assert body["watch_error"] and body["watch"] is None and body["results"]["monitor"] is None
