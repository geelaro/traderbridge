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
