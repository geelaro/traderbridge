"""SQLite work and consistency checks against disposable, file-backed caches."""
from contextlib import closing
from datetime import date
import sqlite3

import pandas as pd
import pytest

from data.cache import CacheManager


def test_date_range_uses_bounded_index_lookups(temp_cache):
    temp_cache.init_schema()
    db = temp_cache.conn
    days = pd.date_range("2000-01-01", periods=10000).strftime("%Y-%m-%d")
    with db:
        db.executemany("INSERT INTO ohlcv_daily(symbol,date) VALUES ('AAA',?)", ((d,) for d in days))
        db.execute("INSERT INTO ohlcv_daily(symbol,date) VALUES ('BBB','1999-12-31')")

    steps = 0

    def progress():
        nonlocal steps
        steps += 1
        return 0

    db.set_progress_handler(progress, 100)
    try:
        assert temp_cache.date_range("aaa") == (days[0], days[-1])
        assert temp_cache.date_range("BBB") == ("1999-12-31", "1999-12-31")
        assert temp_cache.date_range("missing") == (None, None)
    finally:
        db.set_progress_handler(None, 0)
    assert steps < 10


def test_recent_closes_share_one_snapshot_during_other_writer_commit(temp_cache):
    day = date(2026, 1, 5)
    temp_cache.init_schema()
    db = temp_cache.conn
    with db:
        db.executemany("INSERT INTO ohlcv_daily(symbol,date,close) VALUES (?,?,?)",
                       [("AAA", day.isoformat(), 10), ("BBB", day.isoformat(), 20)])
    with closing(CacheManager(temp_cache.db_path)) as writer:
        writer.init_schema()
        changed = []

        def publish(sql):
            if not changed and "FROM ohlcv_daily" in sql and "'BBB'" in sql:
                with writer.conn:
                    writer.conn.execute("UPDATE ohlcv_daily SET close = close + 1")
                changed.append(True)

        db.set_trace_callback(publish)
        try:
            result = temp_cache.recent_closes(["aaa", "BBB", "aaa"], day)
            assert changed
            assert result == {"aaa": [(day.isoformat(), 10)], "BBB": [(day.isoformat(), 20)]}
        finally:
            db.set_trace_callback(None)
    assert not db.in_transaction
    assert temp_cache.recent_closes(["BBB"], day)["BBB"] == [(day.isoformat(), 21)]


def test_recent_closes_preserve_pending_writes(temp_cache):
    temp_cache.init_schema()
    db = temp_cache.conn
    db.execute("INSERT INTO ohlcv_daily(symbol,date,close) VALUES ('AAA','2026-01-05',10)")
    day = date(2026, 1, 5)
    assert temp_cache.recent_closes(["AAA"], day)["AAA"] == [(day.isoformat(), 10)]
    assert db.in_transaction
    db.rollback()
    assert temp_cache.recent_closes(["AAA"], day)["AAA"] == []


def test_resaving_prices_writes_only_changed_rows_including_nulls_and_source(temp_cache, ohlcv):
    rows = ohlcv.iloc[:205].copy()
    rows.iloc[0, rows.columns.get_loc("Close")] = float("nan")
    db = temp_cache.conn
    assert temp_cache.save("aaa", rows, "first") == len(rows)
    before = db.total_changes
    assert temp_cache.save("AAA", rows, "first") == len(rows)
    assert db.total_changes == before

    rows.iloc[0, rows.columns.get_loc("Close")] = 12.
    rows.iloc[-1, rows.columns.get_loc("Low")] = float("nan")
    temp_cache.save("AAA", rows, "first")
    assert db.total_changes - before == 2
    assert temp_cache.load("AAA").Close.iloc[0] == 12.
    assert pd.isna(temp_cache.load("AAA").Low.iloc[-1])
    temp_cache.save("AAA", rows.iloc[:1], "second")
    assert db.total_changes - before == 3
    assert db.execute("SELECT source FROM ohlcv_daily ORDER BY date LIMIT 1").fetchone() == ("second",)


def test_late_price_update_failure_rolls_back_all_chunks_but_not_caller(temp_cache, ohlcv):
    temp_cache.save("AAA", ohlcv)
    db = temp_cache.conn
    db.execute("""CREATE TEMP TRIGGER reject_price BEFORE UPDATE ON ohlcv_daily
                  WHEN NEW.close = -123 BEGIN SELECT RAISE(ABORT, 'bad price'); END""")
    changed = ohlcv.assign(Close=100.)
    changed.iloc[-1, changed.columns.get_loc("Close")] = -123.
    with temp_cache.write_transaction():
        temp_cache.save_metadata("prior", "keep")
        with pytest.raises(sqlite3.IntegrityError, match="bad price"):
            temp_cache.save("AAA", changed)
        assert db.in_transaction
    assert temp_cache.load_metadata("prior") == "keep"
    assert list(temp_cache.load("AAA").Close) == list(ohlcv.Close)


def signal(symbol, **values):
    return dict(dict(scan_date="2026-01-06", symbol=symbol, strategy="weekly", bar_date="2026-01-05",
                     signal=1, price=10., atr=1.), **values)


def test_archive_bulk_replacement_preserves_latest_signal_and_bounded_writes(temp_cache):
    day = "2026-01-06"
    rows = [signal(f"S{i:03}") for i in range(250)]
    rows += [signal("S000", strategy="daily"), signal("s000", price=11., indicators="{}")]
    temp_cache.save_signal(**signal("OLD"))
    statements = []
    temp_cache.conn.set_trace_callback(statements.append)
    try:
        assert temp_cache.save_archive(day, rows, {}, {}, {})
    finally:
        temp_cache.conn.set_trace_callback(None)
    stored = temp_cache.query_signals()
    assert len(stored) == 251
    assert not temp_cache.query_signals(symbol="OLD")
    by_strategy = {r["strategy"]: r for r in temp_cache.query_signals(symbol="s000")}
    assert by_strategy["weekly"]["price"] == 11.
    assert by_strategy["weekly"]["id"] > by_strategy["daily"]["id"]
    assert by_strategy["daily"]["indicators"] == ""
    assert sum("DELETE FROM signal_history" in s for s in statements) <= 2
    assert sum("INSERT INTO signal_history" in s for s in statements) <= 3


def test_failed_signal_replacement_inside_batch_preserves_previous_row(temp_cache):
    temp_cache.save_signal(**signal("AAA"))
    temp_cache.enable_batch()
    temp_cache.save_metadata("pending", "ok")
    with pytest.raises(sqlite3.IntegrityError):
        temp_cache.save_signal(**signal("aaa", signal=None))
    temp_cache.commit_batch()
    assert temp_cache.load_metadata("pending") == "ok"
    assert [row["price"] for row in temp_cache.query_signals()] == [10.]


def test_signal_write_does_not_commit_callers_transaction(temp_cache):
    temp_cache.init_schema()
    temp_cache.conn.execute("BEGIN IMMEDIATE")
    temp_cache.save_signal(**signal("AAA"))
    assert temp_cache.conn.in_transaction
    temp_cache.conn.rollback()
    assert not temp_cache.query_signals()


def test_late_archive_failure_preserves_all_previous_data(temp_cache):
    day = "2026-01-06"
    temp_cache.save_archive(day, [signal("AAA")], {}, {}, {"version": 1})
    rows = [signal(f"S{i:03}") for i in range(205)]
    rows[-1]["signal"] = None
    with pytest.raises(sqlite3.IntegrityError):
        temp_cache.save_archive(day, rows, {}, {}, {"version": 2}, replace=True)
    assert [row["symbol"] for row in temp_cache.query_signals()] == ["AAA"]
    assert temp_cache.conn.execute("SELECT payload FROM market_state_history").fetchone()[0] == '{"version": 1}'


def test_archive_refuses_pending_transaction_without_rolling_it_back(temp_cache):
    temp_cache.init_schema()
    db = temp_cache.conn
    db.execute("BEGIN IMMEDIATE")
    db.execute("INSERT INTO ohlcv_daily(symbol,date) VALUES ('AAA','2026-01-06')")
    with pytest.raises(RuntimeError, match="transaction"):
        temp_cache.save_archive("2026-01-06", [], {}, {}, {})
    assert db.in_transaction
    assert temp_cache.date_range("AAA") == ("2026-01-06", "2026-01-06")
    db.rollback()


def test_duplicate_cannot_hide_invalid_signal_in_same_archive(temp_cache):
    day = "2026-01-06"
    bad = signal("AAA", signal=None)
    with pytest.raises(sqlite3.IntegrityError):
        temp_cache.save_archive(day, [bad, signal("aaa")], {}, {}, {})
    assert not temp_cache.has_archive(day)
    assert not temp_cache.query_signals()
