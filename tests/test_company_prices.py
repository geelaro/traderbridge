from contextlib import closing
import sqlite3

import pytest

from data import company_prices


@pytest.mark.parametrize("funds", [False, True], ids=["marks", "funds"])
def test_batch_marks_share_snapshot_during_concurrent_cache_refresh(tmp_path, monkeypatch, funds):
    path = tmp_path / "prices.db"
    day = "2025-02-03"
    real_connect = sqlite3.connect
    with closing(real_connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
        with writer:
            writer.executemany("INSERT INTO ohlcv_daily VALUES (?,?,?,?)", [
                ("GOOGL", day, 50, "stock"), ("HKDUSD=X", day, 0.12, "FX"),
                ("OLD", "2025-02-02", 7, None), ("INVALID", day, -1, None)])
        queries = []

        def on_query(sql):
            if "FROM ohlcv_daily" in sql:
                queries.append(sql)
                if len(queries) == 2:
                    with writer:
                        writer.execute("UPDATE ohlcv_daily SET close=0.2 WHERE symbol='HKDUSD=X'")

        def traced(*args, **kwargs):
            db = real_connect(*args, **kwargs)
            db.set_trace_callback(on_query)
            return db

        monkeypatch.setattr(sqlite3, "connect", traced)
        symbols = ["GOOGL", "GOOGL", "OLD", "INVALID"] + [f"T{i}" for i in range(497)] + ["HKDUSD=X"]
        if funds:
            result = company_prices.latest_fund_closes(path, symbols, day, day)
            assert result == {"GOOGL": (day, "50.000000"), "HKDUSD=X": (day, "0.120000")}
        else:
            result = company_prices.marks_for_symbols(path, symbols, {day})
            assert result == {("GOOGL", day): dict(close="50.000000", source="stock"),
                              ("HKDUSD=X", day): dict(close="0.120000", source="FX")}
        assert len(queries) == 2
        assert company_prices.marks(path, "GOOGL", "HKDUSD=X", {day})["HKDUSD=X", day]["close"] == "0.200000"


def test_empty_and_missing_cache_do_not_create_files(tmp_path):
    path = tmp_path / "missing.db"
    assert company_prices.marks_for_symbols(path, ["GOOGL"], {"2025-02-03"}) == {}
    assert company_prices.latest_fund_closes(path, ["GOOGL"], "2025-01-01", "2025-02-03") == {}
    assert not path.exists()
    path.touch()
    assert company_prices.marks_for_symbols(path, [], {"2025-02-03"}) == {}
    assert company_prices.marks_for_symbols(path, ["GOOGL"], {"2025-02-03"}) == {}
    assert company_prices.latest_fund_closes(path, ["GOOGL"], "2025-01-01", "2025-02-03") == {}
    assert not path.read_bytes()


def test_fund_close_window_and_precision_on_legacy_cache(tmp_path):
    path = tmp_path / "legacy.db"
    first, last = "2025-01-01", "2025-01-31"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL)")
        db.executemany("INSERT INTO ohlcv_daily VALUES (?,?,?)", [
            ("A", last, 0), ("A", first, 1.2345675), ("A", "2025-02-01", 12),
            ("B", last, 0.0000001), ("B", first, 15),
            ("C", last, float("inf")), ("C", first, None),
        ])
    before = path.read_bytes()
    assert company_prices.latest_fund_closes(path, ["A", "B", "C"], first, last) == {
        "A": (first, "1.234568"), "B": (last, "0.000000"),
    }
    assert path.read_bytes() == before
