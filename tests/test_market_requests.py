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


def test_concurrent_forced_refresh_shares_fetch_but_not_mutable_frames(temp_cache, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor, Future
    from threading import Event
    import data.daily_requests as requests

    started, joined = Event(), Event()

    class TrackedFuture(Future):
        def result(self, timeout=None):
            if not self.done():
                joined.set()
            return super().result(timeout=timeout)

    def load(*args):
        started.set()
        assert joined.wait(5)
        return bars("2025-01-06")

    monkeypatch.setattr(requests, "Future", TrackedFuture)
    src = source("sina", None)
    src.fetch.side_effect = load
    provider = DataProvider(cache=temp_cache, sources=[src])
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(provider.get_daily, "510300", "2025-01-06", "2025-01-06", True)
        assert started.wait(5)
        second = pool.submit(provider.get_daily, " sh510300 ", "2025-01-06", "2025-01-06", True)
        a, b = first.result(5), second.result(5)
    assert src.fetch.call_count == 1
    a.loc[:, "Close"] = 0
    assert b["Close"].iloc[0] == 100
    assert provider.get_daily("510300", "2025-01-06", "2025-01-06")["Close"].iloc[0] == 100


def test_overlapping_windows_recheck_coverage_while_other_symbols_run(temp_cache):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, release = Event(), Event()

    def fetch(symbol, start, end):
        if symbol == "AAPL" and start == "2025-01-06":
            started.set()
            assert release.wait(5)
        return bars("2025-01-06", "2025-01-07", "2025-01-08")

    src = source("tencent", None)
    src.fetch.side_effect = fetch
    provider = DataProvider(cache=temp_cache, sources=[src])
    with ThreadPoolExecutor(3) as pool:
        first = pool.submit(provider.get_daily, "AAPL", "2025-01-06", "2025-01-07")
        assert started.wait(5)
        overlap = pool.submit(provider.get_daily, "AAPL", "2025-01-06", "2025-01-08")
        try:
            other = pool.submit(provider.get_daily, "MSFT", "2025-01-06", "2025-01-07")
            assert len(other.result(5)) == 2
        finally:
            release.set()
        assert len(first.result(5)) == 2 and len(overlap.result(5)) == 3
    assert src.fetch.call_args_list[-1] == call("AAPL", "2025-01-08", "2025-01-08")
    assert src.fetch.call_count == 3


def test_failed_cache_write_does_not_poison_next_request(temp_cache, monkeypatch):
    import pytest

    src = source("tencent", bars("2025-01-06"))
    provider = DataProvider(cache=temp_cache, sources=[src])
    with monkeypatch.context() as patch:
        patch.setattr(temp_cache, "save", MagicMock(side_effect=OSError("disk")))
        with pytest.raises(OSError, match="disk"):
            provider.get_daily("AAPL", "2025-01-06", "2025-01-06")
    assert len(provider.get_daily("AAPL", "2025-01-06", "2025-01-06")) == 1
    assert src.fetch.call_count == 2


def test_partial_source_fills_only_missing_dates_and_keeps_provenance(temp_cache):
    primary = source("sina_us", bars("2025-01-06", "2025-01-08"))
    backup = source("tencent", bars("2025-01-06", "2025-01-07", "2025-01-08", price=101))
    last = source("yahoo_chart", None)
    provider = DataProvider(cache=temp_cache, sources=[primary, backup, last])
    result = provider.get_daily("AAPL", "2025-01-06", "2025-01-08")
    assert result["Close"].tolist() == [100, 101, 100]
    assert provider.get_daily("AAPL", "2025-01-06", "2025-01-08").equals(result)
    primary.fetch.assert_called_once()
    backup.fetch.assert_called_once_with("AAPL", "2025-01-07", "2025-01-07")
    last.fetch.assert_not_called()
    rows = temp_cache.conn.execute("SELECT source FROM ohlcv_daily WHERE symbol='AAPL' ORDER BY date")
    assert [row[0] for row in rows] == ["sina_us", "tencent", "sina_us"]


def test_disjoint_bad_rows_repaired_without_overwriting_good_rows(temp_cache):
    frame = bars("2025-01-06", "2025-01-07", "2025-01-08")
    frame.loc["2025-01-06", "Low"] = 101
    frame["Volume"] = [1000, 0, float("inf")]
    primary = source("sina_us", frame)
    backup = source("tencent", bars("2025-01-06", "2025-01-07", price=101))
    last = source("yahoo_chart", bars("2025-01-08", price=102))
    provider = DataProvider(cache=temp_cache, sources=[primary, backup, last])
    result = provider.get_daily("AAPL", "2025-01-06", "2025-01-08")
    assert result["Close"].tolist() == [101, 100, 102]
    assert result["Volume"].tolist() == [1000, 0, 1000]
    backup.fetch.assert_called_once_with("AAPL", "2025-01-06", "2025-01-08")
    last.fetch.assert_called_once_with("AAPL", "2025-01-08", "2025-01-08")


def test_bad_adapter_and_missing_columns_fall_through(temp_cache):
    primary = source("sina_us", None)
    primary.supports.side_effect = ValueError("bad symbol")
    backup = source("tencent", bars("2025-01-06").drop(columns="High"))
    last = source("yahoo_chart", bars("2025-01-06"))
    provider = DataProvider(cache=temp_cache, sources=[primary, backup, last])
    assert len(provider.get_daily("AAPL", "2025-01-06", "2025-01-06")) == 1
    primary.fetch.assert_not_called()
    last.fetch.assert_called_once()


def test_repair_corrupt_cache_and_ignore_bad_forced_replacement(temp_cache):
    temp_cache.save("AAPL", bars("2025-01-06", "2025-01-07"))
    with temp_cache.conn as db:
        db.execute("UPDATE ohlcv_daily SET close=0 WHERE date='2025-01-07'")
    src = source("tencent", bars("2025-01-07", price=101))
    provider = DataProvider(cache=temp_cache, sources=[src])
    good = provider.get_daily("AAPL", "2025-01-06", "2025-01-07")
    assert good["Close"].tolist() == [100, 101]
    src.fetch.assert_called_once_with("AAPL", "2025-01-07", "2025-01-07")
    bad = bars("2025-01-06", "2025-01-07")
    bad["Close"] = ["malformed", "-10"]
    src.fetch.return_value = bad
    assert provider.get_daily("AAPL", "2025-01-06", "2025-01-07", True).equals(good)


def test_duplicate_session_uses_last_valid_row_without_mutating_source(temp_cache):
    frame = bars("2025-01-07", "2025-01-06", "2025-01-06", "2025-01-06")
    frame.index = frame.index.tz_localize("Asia/Shanghai")
    frame["Close"] = [100, 100, 101, 0]
    before = frame.copy()
    provider = DataProvider(cache=temp_cache, sources=[source("sina", frame)])
    result = provider.get_daily("510300", "2025-01-06", "2025-01-07")
    assert result["Close"].tolist() == [101, 100]
    assert frame.equals(before)


def test_unresolved_partial_gap_is_throttled(temp_cache):
    src = source("sina_us", bars("2025-01-06", "2025-01-08"))
    backup = source("tencent", pd.DataFrame())
    provider = DataProvider(cache=temp_cache, sources=[src, backup])
    for _ in range(2):
        assert len(provider.get_daily("AAPL", "2025-01-06", "2025-01-08")) == 2
    src.fetch.assert_called_once()
    backup.fetch.assert_called_once_with("AAPL", "2025-01-07", "2025-01-07")


def test_fragmented_cache_batches_internal_holes_without_replacing_neighbors(temp_cache):
    days = pd.date_range("2025-01-13", "2025-01-17")
    temp_cache.save("AAPL", bars(*days[::2]), source="seed")
    src = source("sina_us", bars(*days, price=101))
    backup = source("tencent", None)
    provider = DataProvider(cache=temp_cache, sources=[src, backup])
    result = provider.get_daily("AAPL", "2025-01-13", "2025-01-17")
    assert result["Close"].tolist() == [100, 101, 100, 101, 100]
    src.fetch.assert_called_once_with("AAPL", "2025-01-14", "2025-01-16")
    backup.fetch.assert_not_called()


def test_empty_batch_throttles_individual_gaps_and_respects_force_refresh(temp_cache):
    days = pd.date_range("2025-01-13", "2025-01-17")
    temp_cache.save("AAPL", bars(*days[::2]))
    src = source("sina_us", pd.DataFrame())
    provider = DataProvider(cache=temp_cache, sources=[src])
    assert len(provider.get_daily("AAPL", "2025-01-13", "2025-01-17")) == 3
    assert len(provider.get_daily("AAPL", "2025-01-13", "2025-01-15")) == 2
    src.fetch.assert_called_once_with("AAPL", "2025-01-14", "2025-01-16")
    src.fetch.return_value = bars(*days)
    provider.get_daily("AAPL", "2025-01-14", "2025-01-14", True)
    assert len(provider.get_daily("AAPL", "2025-01-13", "2025-01-17")) == 4
    assert src.fetch.call_count == 2


def test_daily_completion_only_notifies_waiters_for_its_own_symbol(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Condition, Event
    import data.daily_requests as daily

    started, waiting, release = Event(), Event(), Event()
    notifications = []

    class TrackedCondition(Condition):
        def wait(self, timeout=None):
            self.waiting = True
            waiting.set()
            return super().wait(timeout)

        def notify_all(self):
            if getattr(self, "waiting", False):
                notifications.append(self)
            return super().notify_all()

    def load():
        started.set()
        assert release.wait(5)
        raise OSError("failed write")

    monkeypatch.setattr(daily, "Condition", TrackedCondition)
    requests = daily.DailyRequests()
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(requests.run, "AAPL", "short", load)
        assert started.wait(5)
        longer = pool.submit(requests.run, "AAPL", "long", lambda: bars("2025-01-07"))
        try:
            assert waiting.wait(5)
            for symbol in ("SPY", "MSFT", "NVDA"):
                assert len(requests.run(symbol, "short", lambda: bars("2025-01-06"))) == 1
            assert not notifications
        finally:
            release.set()
        assert isinstance(first.exception(5), OSError)
        assert len(longer.result(5)) == 1
    assert len(notifications) == 1
    assert not requests._active
