"""Offline daily data checks with real SQLite caches and deterministic sources."""
from unittest.mock import MagicMock, call

import pandas as pd

from data.provider import DataProvider


def bars(*days, price=100):
    return pd.DataFrame({"Open": price, "High": price+1, "Low": price-1, "Close": price, "Volume": 1000},
                        index=pd.DatetimeIndex(days, name="date"))


def source(name, frame):
    adapter = MagicMock()
    adapter.name = name
    adapter.supports.return_value = True
    adapter.fetch.return_value = frame
    return adapter


def test_longer_backtest_backfills_missing_history(temp_cache):
    temp_cache.save("AAPL", bars("2025-01-08", "2025-01-10"))
    src = source("tencent", bars("2025-01-06", "2025-01-07"))
    provider = DataProvider(cache=temp_cache, sources=[src])
    result = provider.get_daily("AAPL", "2025-01-06", "2025-01-10")
    src.fetch.assert_called_once_with("AAPL", "2025-01-06", "2025-01-07")
    assert len(result) == 4  # US markets closed on January 9.
    assert provider.get_daily("AAPL", "2025-01-06", "2025-01-10").equals(result)
    assert src.fetch.call_count == 1


def test_single_missing_session_is_filled_without_replacing_neighbors(temp_cache):
    temp_cache.save("AAPL", bars("2025-01-06", "2025-01-08"))
    src = source("sina_us", bars("2025-01-06", "2025-01-07", "2025-01-08", price=101))
    result = DataProvider(cache=temp_cache, sources=[src]).get_daily("AAPL", "2025-01-06", "2025-01-08")
    src.fetch.assert_called_once_with("AAPL", "2025-01-07", "2025-01-07")
    assert result["Close"].tolist() == [100, 101, 100]


def test_failed_head_does_not_block_tail_or_force_refresh(temp_cache):
    temp_cache.save("AAPL", bars("2025-01-07"))
    src = source("tencent", None)
    src.fetch.side_effect = [pd.DataFrame(), bars("2025-01-08"), bars("2025-01-06")]
    provider = DataProvider(cache=temp_cache, sources=[src])
    for _ in range(2):
        assert len(provider.get_daily("AAPL", "2025-01-06", "2025-01-08")) == 2
    assert src.fetch.call_args_list == [
        call("AAPL", "2025-01-06", "2025-01-06"),
        call("AAPL", "2025-01-08", "2025-01-08"),
    ]
    provider.get_daily("AAPL", "2025-01-06", "2025-01-06", force_refresh=True)
    assert len(provider.get_daily("AAPL", "2025-01-06", "2025-01-08")) == 3


def test_eviction_after_success_refetches_same_tail(temp_cache):
    temp_cache.save("AAPL", bars("2025-01-06"))
    src = source("tencent", bars("2025-01-07"))
    provider = DataProvider(cache=temp_cache, sources=[src])
    provider.get_daily("AAPL", "2025-01-06", "2025-01-07")
    with temp_cache.conn as db:
        db.execute("DELETE FROM ohlcv_daily WHERE symbol='AAPL' AND date='2025-01-07'")
    assert len(provider.get_daily("AAPL", "2025-01-06", "2025-01-07")) == 2
    assert src.fetch.call_count == 2


def test_outside_calendar_coverage_still_requests_tail(temp_cache):
    temp_cache.save("AAPL", bars("1995-01-03"))
    src = source("tencent", bars("1995-01-04"))
    provider = DataProvider(cache=temp_cache, sources=[src])
    assert len(provider.get_daily("AAPL", "1995-01-03", "1995-01-04")) == 2


def test_cn_alias_and_session_close_are_consistent(temp_cache, monkeypatch):
    import data.provider as daily

    src = source("sina", bars("2025-01-06", "2025-01-07"))
    provider = DataProvider(cache=temp_cache, sources=[src])
    now = pd.Timestamp("2025-01-07 06:59Z")
    monkeypatch.setattr(daily, "_utc_now", lambda: now)
    assert len(provider.get_daily("510300", "2025-01-06", "2025-01-07")) == 1
    assert provider.cached_range(" 510300 ") == ("2025-01-06", "2025-01-06")
    now = pd.Timestamp("2025-01-07 07:00Z")
    assert len(provider.get_daily("sh510300", "2025-01-06", "2025-01-07")) == 2
    assert src.fetch.call_args_list == [
        call("SH510300", "2025-01-06", "2025-01-06"),
        call("SH510300", "2025-01-07", "2025-01-07"),
    ]
