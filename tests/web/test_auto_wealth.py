from datetime import date
from decimal import Decimal
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from api.dependencies import get_cache
from api.services import wealth
from data import wealth_archive
from .test_accounts import BASE, READER, WEALTH, add_fund, book, connect, preview, register
from .test_decisions import save


def test_live_and_archive(book, tmp_path, monkeypatch):
    pytest.importorskip("pios_core")
    cache = tmp_path / "prices.db"
    first, second = date(2025, 2, 3), date(2025, 2, 4)
    monkeypatch.setattr(wealth, "latest_close", lambda now: first)
    url = WEALTH + "?automatic=true"
    with connect() as c:
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=cache)
        assert c.get(url, auth=READER).status_code == 403
        assert c.get(url).json()["result"]["issues"] and not book.exists()
        a, b = register(c), register(c, "测试乙")
        assert c.post(a+"/confirm", json=preview(c, a)).status_code == 200
        add_fund(c, a, "opening", 20, "a", debt="30")
        add_fund(c, b, "opening", 50, "b", debt="0")
        assert c.get(url).json()["result"]["net"] is None
        with sqlite3.connect(cache) as db:
            db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
            db.executemany("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,?,'样本')",
                           [(first.isoformat(), 50), (second.isoformat(), 51)])
        live = c.get(url).json()
        assert not live["plan"]["complete"] and not live["result"]["issues"]
        assert Decimal(live["result"]["net"]) == 540 and Decimal(live["result"]["debt"]) == 10
        assert not wealth_archive.location(book).exists()
        assert wealth.archive_close(book, cache, first)
        assert not wealth.archive_close(book, cache, first)
        add_fund(c, a, "deposit", 100, "new", day=second.isoformat())
        live = c.get(url).json()
        assert live["close_day"] == first.isoformat() and Decimal(live["result"]["net"]) == 640
        assert not wealth.archive_close(book, cache, first)
        assert wealth.archive_close(book, cache, second)
        data = c.get(BASE+"/performance").json()
        assert Decimal(data["metrics"]["profit"]) == 10
        assert c.get(WEALTH).json()["version"] == 0
        plan = live["plan"]
        plan.update(complete=True, prices={"GOOGL": dict(value="52", day=second.isoformat(), source="自填")})
        save(c, WEALTH, dict(revision=live["revision"], plan=plan))
        assert Decimal(c.get(url).json()["result"]["net"]) == 660
        assert c.get(BASE+"/performance").json()["points"][-1]["version"] == 1
        assert c.get(WEALTH+"?version=1").json()["plan"]["complete"]


def test_fx_and_missing_opening(book, tmp_path):
    pytest.importorskip("pios_core")
    cache = tmp_path / "prices.db"
    day = date(2025, 2, 3)
    with connect() as c:
        a = register(c)
        assert wealth.automatic(book, cache, day)["result"]["issues"]
        add_fund(c, a, "opening", 100, "a", debt="0", currency="HKD")
        assert not wealth.archive_close(book, cache, day)
        with sqlite3.connect(cache) as db:
            db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
            db.execute("INSERT INTO ohlcv_daily VALUES ('HKDUSD=X','2025-02-03',0.12,'样本')")
        assert Decimal(wealth.automatic(book, cache, day)["result"]["net"]) == 12


def test_scheduler_reuses_market_day_without_rewriting(book, tmp_path, monkeypatch):
    pytest.importorskip("pios_core")
    from api import archive_scheduler as job

    day = date(2025, 2, 3)
    with connect() as c:
        add_fund(c, register(c), "opening", 500, "initial", debt="0")
        monkeypatch.setattr(job, "archive", lambda *args, **kwargs: None)
        monkeypatch.setattr(job, "DataProvider", lambda **kwargs: None)
        monkeypatch.setattr(job, "get_config", lambda: {})
        monkeypatch.setattr(job, "CacheManager", lambda: SimpleNamespace(
            db_path=tmp_path / "empty.db", close=lambda: None))
        job.run(day)
        job.run(day)
        history = wealth_archive.history(book, None, None, [])
        assert list(history) == [day.isoformat()]
        assert c.get(WEALTH).json()["version"] == 0


def test_missing_core_blocks_automatic_valuation_only(book, monkeypatch):
    monkeypatch.setitem(sys.modules, "pios_core", None)
    with connect() as c:
        add_fund(c, register(c), "opening", 500, "initial", debt="0")
        response = c.get(WEALTH + "?automatic=true")
        assert response.status_code == 503 and "pios_core" in response.json()["detail"]
        assert c.get(WEALTH).json()["version"] == 0
        assert not wealth_archive.location(book).exists()


def test_restore_automatic_performance_without_replaying_trades(book, tmp_path):
    pytest.importorskip("pios_core")
    from api.services.portfolio_performance import report
    from data.ledger_backup import backup, backup_archive, restore, restore_archive

    cache = tmp_path / "prices.db"
    with connect() as c:
        a = register(c)
        assert c.post(a+"/confirm", json=preview(c, a)).is_success
        add_fund(c, a, "opening", 100, "cash", debt="0")
    with sqlite3.connect(cache) as db:
        db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
        db.executemany("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,?,'test')",
                       [("2025-02-03", 50), ("2025-02-04", 51)])
    for day in (3, 4):
        assert wealth.archive_close(book, cache, date(2025, 2, day))
    expected = report(book, cache, "SPY")
    assert Decimal(expected["metrics"]["profit"]) == 10
    password = "fixture-only-password"
    vault, history = tmp_path / "book.tbvault", tmp_path / "history.tbvault"
    restored = tmp_path / "restored.pios.db"
    backup(book, vault, password, accounts=True)
    backup_archive(book, history, password)
    restore(vault, restored, password, accounts=True)
    assert not wealth_archive.location(restored).exists()
    original = restored.read_bytes()
    restore_archive(history, restored, password)
    assert restored.read_bytes() == original
    assert report(restored, cache, "SPY") == expected


@pytest.mark.parametrize("fault", ["load", "version", "missing", "signature", "nan", "float", "invalid"])
def test_automatic_valuation_refuses_bad_core_without_archiving(book, tmp_path, monkeypatch, fault):
    from fastapi import HTTPException

    def load(name):
        assert name == "pios_core"
        if fault == "load":
            raise OSError("private path")
        calls = iter(["500.000000", {"nan": "NaN", "float": 100.0, "invalid": "bad"}.get(fault)])

        def total(amounts):
            if fault == "version":
                pytest.fail("incompatible extension must not be called")
            if fault == "signature":
                raise TypeError("private amounts")
            return next(calls)

        return SimpleNamespace(API_VERSION=2 if fault == "version" else 1,
                               sum_amounts=None if fault == "missing" else total)

    with connect() as c:
        add_fund(c, register(c), "opening", 500, "first", debt="0")
        add_fund(c, register(c, "另一户"), "opening", 100, "second", debt="0")
        before = book.read_bytes()
        monkeypatch.setattr(wealth, "import_module", load)
        response = c.get(WEALTH + "?automatic=true")
        assert response.status_code == 503 and "private" not in response.text
        assert c.get(WEALTH).json()["version"] == 0
        with pytest.raises(HTTPException) as error:
            wealth.archive_close(book, tmp_path / "prices.db", date(2025, 2, 3))
        assert error.value.status_code == 503
        assert not wealth_archive.location(book).exists()
        assert book.read_bytes() == before


def test_cold_restart_preserves_automatic_marks_and_manual_access(book, tmp_path):
    from .rollback_server import cold_api
    from .test_accounts import FUNDS, OWNER

    core = pytest.importorskip("pios_core")
    cache = tmp_path / "offline.db"
    with connect() as c:
        add_fund(c, register(c), "opening", 500, "initial", debt="100")
        manual = c.get(WEALTH).json()
        movements = c.get(FUNDS).json()
    for day in (3, 4):
        assert wealth.archive_close(book, cache, date(2025, 2, day))
    archive = wealth_archive.location(book)
    before = book.read_bytes(), archive.read_bytes()
    for missing in (True, False):
        with cold_api(book, cache, missing, OWNER) as api:
            assert api.get(WEALTH).json() == manual
            assert api.get(FUNDS).json() == movements
            live = api.get(WEALTH, params={"automatic": True})
            performance = api.get(BASE + "/performance")
            assets = api.get(FUNDS + "/assets")
            if missing:
                assert live.status_code == performance.status_code == 503
            else:
                assert Decimal(live.json()["result"]["net"]) == 400
                assert [Decimal(p["nav"]) for p in performance.json()["points"]] == [400, 400]
            if missing or not hasattr(core, "currency_assets"):
                assert assets.status_code == 503
            else:
                assert Decimal(assets.json()["totals"][0]["assets"]) == 400
        assert (book.read_bytes(), archive.read_bytes()) == before


def test_one_read_per_book_and_quote_snapshot(book, tmp_path, monkeypatch):
    from api.services import funds, portfolio_performance
    from data import account_ledger as ledger

    pytest.importorskip("pios_core")
    cache = tmp_path / "prices.db"
    day = date(2025, 2, 3)
    with connect() as c:
        a, b = register(c), register(c, "另一户")
        for owner in (b, a):
            assert c.post(owner+"/confirm", json=preview(c, owner)).is_success
            add_fund(c, owner, "opening", 100, "initial", debt="0")
        add_fund(c, a, "opening", 100, "foreign", debt="0", currency="HKD")
    with sqlite3.connect(cache) as db:
        db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
        db.executemany("INSERT INTO ohlcv_daily VALUES (?, '2025-02-03', ?, 'test')",
                       [("GOOGL", 50), ("HKDUSD=X", 0.12)])
    # Existing confirmed snapshots depend on registration order, even when trades
    # arrived in the opposite order.
    with ledger.transaction(book) as db:
        accounts = ledger.accounts(db)
        rows = [r for owner in accounts for r in ledger.history(db, owner["id"])]
        revision = wealth.ledger_digest(accounts, rows, ledger.fund_rows(db))

    connect_db = sqlite3.connect
    statements = []

    def traced(*args, **kwargs):
        db = connect_db(*args, **kwargs)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", traced)
    live = wealth.automatic(book, cache, day)
    assert live["ledger_revision"] == revision
    assert Decimal(live["result"]["net"]) == 1212
    assert len([s for s in statements if "FROM ohlcv_daily" in s]) == 1
    assert len([s for s in statements if "FROM pios_entries" in s]) == 1
    statements.clear()
    funds.overview(book)
    portfolio_performance.report(book, cache, "SPY")
    assert len([s for s in statements if "FROM pios_entries" in s]) == 2
