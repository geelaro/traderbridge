import sqlite3
from types import SimpleNamespace

import pytest

from api.dependencies import get_cache
from api.services import portfolio_performance as service
from .test_accounts import BASE, OPEN, READER, WEALTH, add_fund, book, connect, preview, register
from .test_decisions import save

URL = BASE + "/performance"
DAYS = ("2025-02-03", "2025-02-04", "2025-02-05")


def seed(c, cache, *, skip=False):
    c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=cache)
    a, b = register(c), register(c, "测试B")
    add_fund(c, a, "opening", 500, "initial", debt="0")
    add_fund(c, b, "opening", 0, "initial", debt="0")
    assert c.post(a+"/confirm", json=preview(c, a)).status_code == 200

    def mark(index, price):
        day = DAYS[index]
        plan = dict(base="USD", day=day, complete=True, reserve="100",
                    scope={k.split("/")[-1]: "invest" for k in (a, b)},
                    prices={"GOOGL": dict(value=str(price), day=day, source="样本")})
        save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))

    mark(0, 50)
    add_fund(c, a, "transfer", 100, "internal", peer=b.split("/")[-1], day=DAYS[1])
    add_fund(c, a, "deposit", 100, "deposit", day=DAYS[1])
    if not skip:
        mark(1, 60)
        mark(1, 55)
    add_fund(c, b, "withdrawal", 50, "out", day=DAYS[2])
    add_fund(c, a, "dividend", 6, "distribution", day=DAYS[2])
    add_fund(c, b, "fee", 1, "service", day=DAYS[2])
    sell = dict(OPEN, day=DAYS[2], kind="sell", quantity="2", price="60", fee="1", external_id="sell")
    assert c.post(a+"/confirm", json=preview(c, a, sell)).status_code == 200
    mark(2, 50)
    with sqlite3.connect(cache) as db:
        db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
        db.executemany("INSERT INTO ohlcv_daily VALUES ('SPY',?,?,'样本')", zip(DAYS, [100, 105, 102]))
    return a


def test_empty_and_permissions(book, tmp_path):
    with connect() as c:
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=tmp_path/"missing")
        assert c.get(URL, auth=READER).status_code == 403
        assert c.get(URL+"?benchmark=GOOGL").status_code == 422
        assert c.get(URL+"?start=2025-02-04&end=2025-02-03").status_code == 422
        assert not c.get(URL).json()["points"] and not book.exists()


def test_dated_report(book, tmp_path, monkeypatch):
    pytest.importorskip("pios_core")
    with connect() as c:
        a = seed(c, tmp_path/"prices.db")
        response = c.get(URL)
        assert "no-store" in response.headers["cache-control"]
        data = response.json()
        assert not data["issues"], data
        assert [p["version"] for p in data["points"]] == [1, 3, 4]
        r = data["metrics"]
        assert r["net_flow"] == "50.000000" and r["profit"] == "24.000000"
        assert r["twr"] == pytest.approx(1.05 * 1124 / 1150 - 1)
        assert r["excess"] == pytest.approx(r["twr"] - .02)
        stats = data["attribution"]
        assert stats["residual"] == "5.000000" and stats["costs"] == "2.000000"
        assert stats["stocks"]["GOOGL"] == stats["sectors"]["Technology"] == "19.000000"
        assert stats["wins"] == stats["sales"] == 1 and stats["expectancy"] == "19.000000"
        sub = c.get(URL+"?start="+DAYS[1]+"&benchmark=SMH").json()
        assert sub["metrics"]["benchmark"] is None and sub["metrics"]["profit"] == "-26.000000"
        with monkeypatch.context() as patch:
            patch.setattr(service, "import_module", lambda _: None)
            assert c.get(URL).status_code == 503
        with monkeypatch.context() as patch:
            def load_failure(name):
                raise OSError("private path")
            patch.setattr(service, "import_module", load_failure)
            failed = c.get(URL)
            assert failed.status_code == 503 and "private" not in failed.text
        add_fund(c, a, "deposit", 20, "revision", day=DAYS[1])
        stale = c.get(URL).json()
        assert stale["metrics"] is None and "补录" in stale["issues"][0]


def test_missing_flow_day_keeps_verifiable_results(book, tmp_path):
    pytest.importorskip("pios_core")
    with connect() as c:
        seed(c, tmp_path/"prices.db", skip=True)
        data = c.get(URL).json()
        assert data["metrics"]["twr"] is None and data["metrics"]["annual_mwr"] is not None
        assert data["points"][1]["nav"] is None and DAYS[1] in str(data["issues"])


def test_cross_scope_transfers_and_fx_gap(book, tmp_path):
    pytest.importorskip("pios_core")
    with connect() as c:
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=tmp_path/"missing")
        a, b = register(c), register(c, "生活账户")
        left, right = a.split("/")[-1], b.split("/")[-1]
        add_fund(c, a, "opening", 1000, "capital", debt="0")
        add_fund(c, b, "opening", 50, "reserve", debt="0")
        add_fund(c, a, "opening", 0, "foreign", debt="0", currency="CNY")

        def mark(i):
            plan = dict(base="USD", day=DAYS[i], complete=True, reserve="0",
                        scope={left: "invest", right: "personal"})
            if i == 2:
                plan["rates"] = {"CNY": dict(value="0.14", source="样本", day=DAYS[i])}
            save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))

        mark(0)
        add_fund(c, b, "transfer", 30, "in", peer=left, day=DAYS[1])
        add_fund(c, a, "transfer", 10, "out", peer=right, day=DAYS[1])
        mark(1)
        r = c.get(URL).json()["metrics"]
        assert r["net_flow"] == "20.000000" and r["twr"] == 0 and r["profit"] == "0.000000"
        add_fund(c, a, "deposit", 100, "fx", currency="CNY", day=DAYS[2])
        mark(2)
        data = c.get(URL).json()
        assert data["metrics"] is None and "换算" in str(data["issues"])


def test_validation_reuses_only_identical_ledger_ranges(monkeypatch):
    accounts = [{"id": "a"}, {"id": "b"}]
    trades = [dict(account_id="a", day=DAYS[0], cancelled=1)]
    cash = [dict(account_id="a", day=DAYS[2])]
    digest = service.ledger_digest

    def snapshot(owners, events):
        return dict(plan=dict(scope={"a": "invest"}, base="USD"), accounts=owners,
                    result=dict(issues=[]), ledger_revision=digest(owners, trades, events))

    snapshots = {day: snapshot(accounts, cash if day == DAYS[2] else []) for day in reversed(DAYS)}
    calls = []

    def count(*args):
        calls.append(args)
        return digest(*args)

    monkeypatch.setattr(service, "ledger_digest", count)

    def validate():
        return service._validate(snapshots, accounts, trades, cash, {"a"}, "USD")

    assert validate() is None
    assert len(calls) == 2
    snapshots[DAYS[0]] = snapshot(accounts[:1], [])
    assert validate() is None
    snapshots[DAYS[0]] = snapshot(accounts, [])
    snapshots[DAYS[0]]["ledger_revision"] = "mismatch"
    assert DAYS[0] in validate()
    snapshots[DAYS[0]] = snapshot(accounts, [])
    trades[0]["cancelled"] = 0
    assert DAYS[2] in validate()
