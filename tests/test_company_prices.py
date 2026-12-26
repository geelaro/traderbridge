from contextlib import closing
import sqlite3

from data import company_prices


def test_batch_marks_share_snapshot_during_concurrent_cache_refresh(tmp_path, monkeypatch):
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
        result = company_prices.marks_for_symbols(path, symbols, {day})
        assert len(queries) == 2
        assert result == {("GOOGL", day): dict(close="50.000000", source="stock"),
                          ("HKDUSD=X", day): dict(close="0.120000", source="FX")}
        assert company_prices.marks(path, "GOOGL", "HKDUSD=X", {day})["HKDUSD=X", day]["close"] == "0.200000"


def test_empty_and_missing_cache_do_not_create_files(tmp_path):
    path = tmp_path / "missing.db"
    assert company_prices.marks_for_symbols(path, ["GOOGL"], {"2025-02-03"}) == {}
    assert not path.exists()
    path.touch()
    assert company_prices.marks_for_symbols(path, [], {"2025-02-03"}) == {}
    assert company_prices.marks_for_symbols(path, ["GOOGL"], {"2025-02-03"}) == {}
    assert not path.read_bytes()
