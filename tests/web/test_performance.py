from datetime import date

import pytest

from api.main import app, get_cache
from api.services import performance
from data.cache import CacheManager
from .support import _Provider, _client


def test_pnl_is_historical_and_hypothetical_per_share(monkeypatch):
    provider = _Provider()

    class FakeCache:
        def query_trade_pnl(self, limit=10000):
            return [
                {"symbol": "AAPL", "side": "SELL", "qty": 1,
                 "entry_price": 100, "exit_price": 110, "pnl": 10,
                 "pnl_pct": 10, "exit_date": "2024-02-22", "order_id": "past"},
                {"symbol": "AAPL", "side": "SELL", "qty": 1,
                 "entry_price": 100, "exit_price": 120, "pnl": 20,
                 "pnl_pct": 20, "exit_date": "2024-03-01", "order_id": "future"},
            ]

    monkeypatch.setattr(performance, "compute_hypothetical_positions", lambda *args: [
        {"symbol": "AAPL", "entry_price": 100, "current_price": 105,
         "shares": 999, "direction": "LONG", "entry_date": "2024-02-01"},
    ])
    app.dependency_overrides[get_cache] = FakeCache
    with _client(provider) as client:
        response = client.get("/api/v1/pnl?period=all&date=2024-02-23")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["realized"]["total"] == 10
    assert body["realized"]["n_trades"] == 1
    assert body["unrealized"]["total"] == 5
    assert body["unrealized"]["by_symbol"][0]["shares"] == 1
    assert body["unrealized_basis"] == "hypothetical_per_share"
    assert body["mixed_total"] == 15


def test_operations_reports_quality_and_does_not_acknowledge_splits(tmp_path, monkeypatch):
    provider = _Provider()
    cache = CacheManager(db_path=str(tmp_path / "operations.db"))
    cache.save_metadata("splits_hash", "old-hash")
    cache.record_source_health("test-source", success=True)
    monkeypatch.setattr(cache, "save_metadata", lambda *args: pytest.fail("GET wrote metadata"))
    with _client(provider, cache=cache) as client:
        response = client.get("/api/v1/operations?date=2024-02-23")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data_quality"][0]["symbol"] == "AAPL"
    assert body["data_quality"][0]["data_as_of"] == "2024-02-23"
    assert body["source_health"]["sources"][0]["source"] == "test-source"
    assert body["splits_changed"] is True
    assert cache.load_metadata("splits_hash") == "old-hash"
    cache.close()


def test_historical_pnl_excludes_later_trades_before_limit(temp_cache, monkeypatch):
    temp_cache.save_trade_pnl("TEST", "SELL", 1, 100, 105, "2024-02-23", "past")
    with temp_cache.write_transaction():
        temp_cache.conn.executemany(
            "INSERT INTO trade_pnl VALUES ('TEST', 'SELL', 1, 100, 101, 1, 1, '2024-02-24', ?)",
            ((f"future-{i}",) for i in range(10_001)),
        )
    monkeypatch.setattr(performance, "compute_hypothetical_positions", lambda *args: [])
    with _client(_Provider(), cache=temp_cache) as client:
        response = client.get("/api/v1/pnl?period=all&date=2024-02-23")
    assert response.status_code == 200
    body = response.json()
    assert body["realized"]["total"] == 5
    assert [row["order_id"] for row in body["realized"]["trades"]] == ["past"]


def test_pnl_sections_match_combined_and_skip_unrelated_work(monkeypatch):
    calls = []

    class Cache:
        def query_trade_pnl(self, limit):
            calls.append("ledger")
            return [dict(symbol="AAPL", side="SELL", qty=1, entry_price=100, exit_price=104,
                         pnl=4, pnl_pct=4, exit_date="2024-02-20")]

    def positions(*args):
        calls.append("strategy")
        return [dict(symbol="AAPL", entry_price=100, current_price=105, direction="LONG",
                     shares=99, entry_date="2024-02-01")]

    monkeypatch.setattr(performance, "compute_hypothetical_positions", positions)
    with _client(_Provider(), cache=Cache()) as client:
        url = "/api/v1/pnl"
        query = "?date=2024-02-23&period=7d"
        combined = client.get(url + query).json()
        calls.clear()
        realized = client.get(url + "/realized" + query).json()
        assert realized == {k: combined[k] for k in ("as_of", "period", "since", "until", "realized")}
        assert calls == ["ledger"]
        strategy = client.get(url + "/strategy?date=2024-02-23").json()
        assert strategy == {k: combined[k] for k in ("as_of", "unrealized_basis", "unrealized")}
        assert calls == ["ledger", "strategy"]
        assert client.get(url + "/realized?period=bad").status_code == 422
