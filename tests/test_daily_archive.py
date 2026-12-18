import json
from datetime import date, datetime, timezone
from threading import Event

import pandas as pd
import pytest

from api.services import daily_archive as service
from data import holdings
from data.cache import CacheManager
from api import archive_scheduler as job

DAY = date(2026, 12, 14)
END = DAY.isoformat()
CONFIG = {"watchlist": [{"symbol": "MU", "active": "weekly_macd"}]}
SIGNAL = dict(scan_date=END, symbol="MU", strategy="weekly_macd", bar_date="2026-12-11",
              signal=0, price=100., atr=2.)


@pytest.mark.parametrize("utc,expected", [
    ("2026-12-14T22:29", "2026-12-11"),
    ("2026-12-14T22:30", END),
    ("2026-07-06T22:30", "2026-07-06"),
    ("2026-12-26T22:30", "2026-12-24"),
])
def test_scheduled_session(utc, expected):
    slot = job.due_slot(datetime.fromisoformat(utc).replace(tzinfo=timezone.utc))
    assert (slot.hour, slot.minute) == (6, 30)
    assert job.latest_close(slot).isoformat() == expected


@pytest.fixture
def cache(tmp_path):
    db = CacheManager(tmp_path / "archive.db")
    yield db
    db.close()


def test_archive(monkeypatch, cache):
    def scan(self, config, target_date):
        assert target_date == END
        self.cache.save_signal(**SIGNAL)

    def market(*args, include_realtime):
        assert not include_realtime
        return dict(errors=[], benchmarks=[])

    monkeypatch.setattr(service.SignalScanner, "scan", scan)
    monkeypatch.setattr(service, "build_market_state", market)
    monkeypatch.setattr(service, "build_positions", lambda *args: dict(
        items=[dict(symbol="MU", price_as_of=END)], errors=[]))
    assert service.archive(CONFIG, DAY, cache, None) == (1, [])
    assert service.archive(CONFIG, DAY, cache, None) is None
    assert not cache.save_archive(END, [], {}, {}, {})
    assert len(cache.query_signals()) == 1
    assert cache.query_signals()[0]["bar_date"] == "2026-12-11"
    snapshot = cache.conn.execute("SELECT payload FROM portfolio_daily_snapshot").fetchone()
    assert json.loads(snapshot[0])["items"] == []
    assert cache.conn.execute("SELECT count(*) FROM strategy_position_history").fetchone()[0] == 1
    with pytest.raises(ValueError):
        cache.save_archive(END, [dict(SIGNAL, price=20)], {}, {}, {"x": float("nan")}, replace=True)
    assert cache.query_signals()[0]["price"] == 100
    assert cache.has_archive(END)


def test_archive_replaces_earlier_scans_and_freezes_the_whole_day(cache):
    cache.save_signal(**dict(SIGNAL, symbol="NVDA"))
    assert cache.save_archive(END, [SIGNAL], {}, {}, {})
    assert [r["symbol"] for r in cache.query_signals()] == ["MU"]
    cache.save_signal(**dict(SIGNAL, signal=-1))
    cache.save_signal(**dict(SIGNAL, symbol="AAPL"))
    assert [(r["symbol"], r["signal"]) for r in cache.query_signals()] == [("MU", 0)]
    assert cache.save_archive(END, [dict(SIGNAL, signal=1)], {}, {}, {}, replace=True)
    assert [r["signal"] for r in cache.query_signals()] == [1]


def test_empty_scan(cache):
    with pytest.raises(RuntimeError):
        service.archive({"watchlist": []}, DAY, cache, None)
    assert not cache.has_archive(END)


def test_missing_signal_and_stale_price():
    positions = dict(items=[dict(symbol="MU", price_as_of="2026-12-11")])
    gaps = service.coverage_gaps(CONFIG, END, [], positions)
    assert len(gaps) == 2 and "MU/weekly_macd" in gaps


def test_manual_snapshot(cache):
    with holdings.ledger(cache.db_path, writing=True) as db:
        db.executemany("""INSERT INTO manual_entries(symbol, day, kind, quantity, price, fee)
                          VALUES ('MU', ?, 'buy', '2', '10', '1')""", [(END,), ("2026-12-15",)])

    class Provider:
        def get_daily(self, symbol, start, end):
            return pd.DataFrame({"Close": [15, 20]}, index=pd.to_datetime([END, "2026-12-15"]))

    item, = service.portfolio_snapshot(CONFIG, DAY, cache, Provider())["items"]
    assert item["quantity"] == "2" and item["basis"] == "21"
    assert item["unrealized"] == "9" and item["currency"] == "USD"
    missing, = service.portfolio_snapshot(CONFIG, DAY, cache, None)["items"]
    assert missing["value"] is None


def test_schedule_recovers_on_next_slot(monkeypatch):
    times = iter(["2026-12-15T06:29", "2026-12-15T06:29",
                  "2026-12-15T06:29", "2026-12-15T06:29",
                  "2026-12-15T06:30", "2026-12-15T06:30"])

    class Clock:
        @staticmethod
        def now(zone):
            return datetime.fromisoformat(next(times)).replace(tzinfo=zone)

    calls = []

    def run(day):
        calls.append(day)
        if len(calls) == 1:
            raise RuntimeError("failed")

    monkeypatch.setattr(job, "datetime", Clock)
    monkeypatch.setattr(job, "run", run)
    stop = Event()
    monkeypatch.setattr(stop, "wait", lambda seconds: None)
    with pytest.raises(StopIteration):
        job.schedule(stop)
    assert calls == [date(2026, 12, 11), DAY]


def test_api_lifespan_owns_one_scheduler(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app

    monkeypatch.delenv("TRADERBRIDGE_DAILY_ARCHIVE")
    monkeypatch.setenv("TRADERBRIDGE_DB", str(tmp_path / "api.db"))
    entered, blocked, exited = Event(), Event(), Event()
    calls = []

    def scheduled(stop):
        calls.append(stop)
        entered.set()
        stop.wait(5)
        exited.set()

    original = job.sqlite3.connect

    def connect(*args, **kwargs):
        if entered.is_set():
            blocked.set()
        return original(*args, **kwargs)

    monkeypatch.setattr(job, "schedule", scheduled)
    monkeypatch.setattr(job.sqlite3, "connect", connect)
    with TestClient(app) as client:
        assert entered.wait(2)
        assert client.get("/api/v1/health").json() == {"status": "ok"}
        with TestClient(app):
            assert blocked.wait(2)
        assert len(calls) == 1 and not exited.is_set()
    assert exited.is_set() and calls[0].is_set()
    entered.clear()
    with TestClient(app):
        assert entered.wait(2)
    assert len(calls) == 2 and calls[1].is_set()


def test_disabled_api_does_not_schedule(monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app

    started = Event()
    monkeypatch.setattr(job, "supervise", lambda stop: started.set())
    with TestClient(app):
        pass
    assert not started.is_set()


def test_snapshot_prices_listed_funds_and_preserves_unknown_balances(cache):
    with holdings.ledger(cache.db_path, writing=True) as db:
        db.executemany("""INSERT INTO manual_entries(symbol, day, kind, quantity, price, fee)
                          VALUES (?, ?, 'buy', '2', '10', '1')""", [("EUV", END), ("XYZ", END)])

    class Provider:
        def get_daily(self, symbol, *args, **kwargs):
            assert symbol == "EUV"
            return pd.DataFrame({"Close": [12.]}, index=pd.to_datetime([END]))

    config = {"watchlist": [{"symbol": "EUV"}]}
    rows = service.portfolio_snapshot(config, DAY, cache, Provider())["items"]
    assert [(r["symbol"], r["status"]) for r in rows] == [("EUV", "pending"), ("XYZ", "unknown")]
    assert all(r["basis"] == "21" for r in rows)
    assert float(rows[0]["value"]) == 24 and rows[1]["value"] is None
