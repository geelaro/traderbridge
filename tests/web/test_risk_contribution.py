import sqlite3
from types import SimpleNamespace

import exchange_calendars as xcals
import pytest

from api.dependencies import get_cache
from .test_accounts import READER, WEALTH, add_fund, book, connect, preview, register
from .test_decisions import save


def test_confirmed_risk_windows(book, tmp_path):
    core = pytest.importorskip("pios_core")
    if not hasattr(core, "risk_contribution"):
        pytest.skip("needs pios_core 0.23.0")
    url = WEALTH + "/risk-contribution"
    cache = tmp_path / "prices.db"
    day = "2025-02-05"
    days = [s.date().isoformat() for s in xcals.get_calendar("XNYS").schedule.loc[:day].tail(61).index]
    with connect() as c:
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=cache)
        assert c.get(url, auth=READER).status_code == 403
        assert c.get(url).status_code == 409
        a, b = register(c), register(c, "账户乙")
        for key in (a, b):
            add_fund(c, key, "opening", 500, "initial", debt="0")
            assert c.post(key+"/confirm", json=preview(c, key)).is_success
        plan = dict(base="USD", day=day, complete=True, reserve="0",
                    scope={k.split("/")[-1]: "invest" for k in (a, b)},
                    prices={"GOOGL": dict(value="50", day=day, source="样本")})
        save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
        with sqlite3.connect(cache) as db:
            db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
            db.executemany("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,?,'fixture')",
                           [(d, 50+i%3) for i,d in enumerate(days)])
            db.execute("INSERT INTO ohlcv_daily VALUES ('GOOGL','2025-02-06',1000,'future')")
        data = c.get(url).json()
        assert data["symbols"] == ["GOOGL"] and data["sessions"] == days
        for w in data["windows"]:
            assert w["coverage"] == 1 and w["metrics"]["weights"] == [0.5]
            assert w["metrics"]["contributions"] == pytest.approx([1])
        with sqlite3.connect(cache) as db:
            db.execute("DELETE FROM ohlcv_daily WHERE date=?", (days[10],))
        updated = c.get(url).json()
        assert updated["price_revision"] != data["price_revision"]
        short, long = updated["windows"]
        assert short["metrics"] and long["metrics"] is None and long["samples"] == 58
        assert long["missing"]["GOOGL"] == [days[10]]
        add_fund(c, a, "deposit", 20, "new", day=day)
        stale = c.get(url).json()
        assert stale["issues"] and not stale["windows"]
