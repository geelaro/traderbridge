from contextlib import closing
from datetime import datetime, timezone
import sqlite3
from types import SimpleNamespace

import exchange_calendars as xcals
import pytest

from api.dependencies import get_cache
from data import vix_history
from utils.market_calendar import latest_close
from .test_accounts import BUDGET, READER, WEALTH, book, connect
from .test_candidate_risk import setup_budget
from .test_decisions import save

URL = WEALTH + "/vix"


def seed(c, cache, mp):
    c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=cache)
    rules, plan = setup_budget(c, cache, mp)
    rules["positions"]["GOOGL"]["bucket"] = plan["bucket"] = "active"
    save(c, BUDGET, dict(revision=c.get(BUDGET).json()["revision"], rules=rules, checked=True, proposal=plan))
    end = latest_close(datetime.now(timezone.utc)).isoformat()
    dates = xcals.get_calendar("XNYS").schedule.loc[:end].tail(1260).index
    days = [d.date().isoformat() for d in dates]
    with closing(sqlite3.connect(cache)) as db, db:
        db.executemany("INSERT INTO ohlcv_daily VALUES ('SPY',?,?,'test')",
                       [(d, 100+i%2) for i, d in enumerate(days)])
        db.execute("INSERT INTO ohlcv_daily VALUES ('^VIX','2099-01-01',50,'future')")
    rows = [(d, 21) for d in days[:-1]] + [(end, 15)]
    assert vix_history.append(cache, rows, "2020-01-01") == 1260
    assert vix_history.append(cache, rows, "2020-01-02") == 0
    assert not vix_history.read(cache, days[0], end, "2019-01-01")
    return days


def test_vix_owner_review(book, monkeypatch, tmp_path):
    if not hasattr(pytest.importorskip("pios_core"), "vix_market"):
        pytest.skip("needs pios_core 0.26.0")
    cache = tmp_path / "cache.db"
    with connect() as c:
        days = seed(c, cache, monkeypatch)
        assert c.get(URL, auth=READER).status_code == 403
        result = c.get(URL).json()
        assert c.get(URL).json() == result
        m = result["market"]
        assert m["day"] == days[-1] and m["stages"] == [20, 16]
        assert m["ranks"] == pytest.approx([1/252, 1/756, 1/1260])
        assert m["changes"][2] == pytest.approx(15/21-1)
        assert m["ma"] is not None and m["drawdown"] == m["recent_drawdown"] == 0
        account = result["portfolio"]["positions"][0]["account"]
        body = dict(account=account, assigned={account:'50'}, symbol="GOOGL", frozen={account:"10"},
                    sale="100", cost="2", reason="maintain", revision=result["revision"])
        def run(**changes):
            return c.post(URL+"/simulate", json={**body, **changes})
        response = run()
        assert response.status_code == 200, response.text
        rows = response.json()["rows"]
        assert rows[0][2] == "440.000000" and rows[1][2] == "538.000000"
        assert rows[1][0] == "450.000000" and rows[1][3] == "60.000000"
        assert run(sale="501").status_code == 422
        assert run(frozen={account:"460"}).status_code == 422
        assert run(assigned={account:"49"}).status_code == 422
        assert run(frozen={}).status_code == 409
        assert run().json() == response.json()
        assert len(c.get(BUDGET).json()["pending"]) == 1
        with closing(sqlite3.connect(vix_history.archive_path(cache))) as db, db:
            db.execute("DELETE FROM observations WHERE day=?", (days[-2],))
        gap = c.get(URL).json()
        assert not gap["market"]["event"] and gap["market"]["changes"][1] is None
        assert gap["portfolio"]["limits"]
        with closing(sqlite3.connect(cache)) as db, db:
            db.execute("INSERT INTO ohlcv_daily VALUES ('SPY','2020-01-02',120,'test')")
        partial = c.get(URL).json()["market"]
        assert partial["drawdown"] is None and partial["recent_drawdown"] == 0
        assert run().status_code == 409
        assert run(revision=gap["revision"]).status_code == 409


def test_separate_funding_and_repayment(monkeypatch):
    from api.services import vix
    from api.schemas.vix import Simulation
    from fastapi import HTTPException

    if not hasattr(pytest.importorskip("pios_core"), "vix_simulation"):
        pytest.skip("needs pios_core 0.26.0")
    portfolio = dict(issues=[], accounts=[dict(id="a", alias="A", cash="10"), dict(id="b", alias="B", cash="190")],
                     positions=[dict(account="a", symbol="TEST", loan="60", value="300", stress="10")],
                     capital="1000", exposure="900", debt="100", cash="200", pending="40", loss="110")
    state = dict(portfolio=portfolio, market=dict(issues=[], event=None), revision="a"*64)
    monkeypatch.setattr(vix, "overview", lambda *_: state)
    body = Simulation(revision=state["revision"], account="a", symbol="TEST", sale="100", cost="2",
                      frozen={"a":"5", "b":"5"}, assigned={"a":"5", "b":"35"}, reason="hold")
    hold, repay, retain = vix.simulate(None, None, body)["rows"]
    assert hold[2] == "150.000000"
    assert repay[1:3] == ["40.000000", "188.000000"]
    assert retain[1:3] == ["100.000000", "248.000000"]
    bad = body.model_copy(update={"assigned":{"a":"6", "b":"34"}})
    with pytest.raises(HTTPException) as error:
        vix.simulate(None, None, bad)
    assert error.value.status_code == 422
