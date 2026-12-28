from datetime import date, timedelta

from data.cache import CacheManager
from .support import _client, _Provider


def test_trends_only_return_valid_cached_watchlist_bars(tmp_path):
    cache = CacheManager(db_path=str(tmp_path / "trends.db"))
    cache.init_schema()
    today = date.today()
    with cache.conn:
        cache.conn.executemany("INSERT INTO ohlcv_daily(symbol,date,close) VALUES (?,?,?)", [
            ("AAPL", (today - timedelta(days=i)).isoformat(), 100 + i) for i in range(1, 34)
        ] + [
            ("AAPL", (today + timedelta(days=1)).isoformat(), 999),
            ("AAPL", today.isoformat(), float("inf")),
            ("SPY", today.isoformat(), 500),
            ("BAD", today.isoformat(), -2),
        ])
    provider = _Provider()
    symbols = ["AAPL", "BAD", "EMPTY"]
    with _client(provider, config=lambda: {"watchlist": [{"symbol": s} for s in symbols]}, cache=cache) as client:
        result = client.get("/api/v1/config/watchlist/trends")
        assert result.status_code == 200
        assert result.json() == {
            "AAPL": [[(today - timedelta(days=i)).isoformat(), 100 + i] for i in range(30, 0, -1)],
            "EMPTY": [], "BAD": [],
        }
    assert not provider.calls
