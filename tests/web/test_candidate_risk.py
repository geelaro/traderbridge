import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal

import exchange_calendars as xcals
import pytest

from api.services import candidate_risk
from utils.market_calendar import latest_close
from .test_accounts import BUDGET, WEALTH, add_fund, book, connect, preview, register
from .test_decisions import save


def setup_budget(c, cache, mp):
    mp.setattr(candidate_risk, "default_db_path", lambda: cache)
    cutoff = latest_close(datetime.now(timezone.utc)).isoformat()
    dates = xcals.get_calendar("XNYS").schedule.loc[:cutoff].tail(61).index
    with closing(sqlite3.connect(cache)) as db, db:
        db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
        db.executemany("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,?,'sample')",
                       [(d.date().isoformat(), 100+i%2) for i, d in enumerate(dates)])
    a = register(c)
    add_fund(c, a, "opening", 500, "init", debt="0")
    assert c.post(a+"/confirm", json=preview(c, a)).is_success
    day = date.today().isoformat()
    plan = dict(day=day, complete=True, base="USD", reserve="0", scope={a.split("/")[-1]: "invest"},
                prices={"GOOGL": dict(value="50", day=day, source="sample")})
    save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
    tags = dict(bucket="core", industry="tech", factors=["AI"])
    rules = dict(targets=dict(core=55, active=35, reserve=10), basis="sample",
                 positions={"GOOGL": dict(**tags, stress=10)}, volatility_cap="10",
                 limits=dict(single=5, portfolio=20, symbol=95, industry=95, factor=95, liquidity=10))
    save(c, BUDGET, dict(revision=c.get(BUDGET).json()["revision"], rules=rules, checked=True))
    return rules, dict(**tags, amount="50", loss="20", symbol="GOOGL")


def test_dynamic_budget(book, tmp_path, monkeypatch):
    if not hasattr(pytest.importorskip("pios_core"), "candidate_risk"):
        pytest.skip("needs pios_core 0.25.0")
    cache = tmp_path / "closes.db"
    with connect() as c:
        rules, plan = setup_budget(c, cache, monkeypatch)

        def inspect(amount="50", cap="10"):
            return c.post(BUDGET+"/preview", json=dict(revision=c.get(BUDGET).json()["revision"],
                          checked=True, rules=dict(rules, volatility_cap=cap),
                          proposal=dict(plan, amount=amount))).json()

        def confirm(state):
            return c.post(BUDGET+"/confirm", json=dict(token=state["token"])).status_code

        assert confirm(inspect(cap=None)) == 409
        assert confirm(inspect(cap="30")) == 409
        large = inspect("200")
        windows = large["report"]["comparison"]["windows"]
        balances = large["report"]["comparison"]["balances"]
        assert [[Decimal(b[k]) for k in ("net_cash", "stress", "remaining", "available")] for b in balances] == [
            [500, 50, 150, 400], [300, 70, 130, 200]]
        assert len(windows) == 2
        for row in windows:
            assert row["before"]["headroom"] > 0 > row["after"]["headroom"]
            assert row["after"]["volatility"] == pytest.approx(1.4 * row["before"]["volatility"])
        assert confirm(large) == 409
        assert confirm(inspect()) == 200
        second = inspect("100")
        comparison = second["report"]["comparison"]
        assert Decimal(comparison["before"]["GOOGL"]) == 550
        assert Decimal(comparison["after"]["GOOGL"]) == 650
        assert confirm(second) == 409
        stale = inspect()
        assert stale["report"]["allowed"]
        with closing(sqlite3.connect(cache)) as db, db:
            db.execute("UPDATE ohlcv_daily SET source='revised'")
        assert confirm(stale) == 409
        with closing(sqlite3.connect(cache)) as db, db:
            db.execute("DELETE FROM ohlcv_daily WHERE date=(SELECT min(date) FROM ohlcv_daily)")
        missing = inspect()
        short, long = missing["report"]["comparison"]["windows"]
        assert short["after"] and not long["after"] and long["samples"] == 59
        assert confirm(missing) == 409
        state = c.get(BUDGET).json()
        save(c, BUDGET, dict(revision=state["revision"], checked=True, rules=rules,
                             release=state["pending"][0]["id"]))
        assert not c.get(BUDGET).json()["pending"]
        with closing(sqlite3.connect(cache)) as db, db:
            db.execute("UPDATE ohlcv_daily SET close=100")
        flat = inspect()
        assert flat["report"]["comparison"]["windows"][0]["after"] is None
        assert any("方差" in message for message in flat["report"]["issues"])
        assert confirm(flat) == 409
        assert not c.get(BUDGET).json()["pending"]
        rules.pop("volatility_cap")
        save(c, BUDGET, dict(revision=c.get(BUDGET).json()["revision"], rules=rules, checked=True))
        optional = inspect(cap=None)
        assert optional["report"]["comparison"]["issues"]
        assert optional["report"]["allowed"]
        assert confirm(optional) == 200


def test_missing_core_blocks_dynamic_limit(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "pios_core", None)
    value = dict(base="USD", lines=[])
    result = candidate_risk.compare(value, {}, [], None, {}, "5")
    assert "pios_core" in result["issues"][0]
    assert not result["windows"]
