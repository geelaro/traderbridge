"""Offline SQLite workload. Run with pipenv run python -m tests.benchmark_cache_work."""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from utils.bootstrap import setup_runtime

setup_runtime()

import pandas as pd

from api.services.audit import build_signal_history
from data.cache import CacheManager


def measure_prices(cache):
    days = pd.date_range("1990-01-01", periods=10_000, name="date")
    bars = pd.DataFrame(dict(Open=10., High=12., Low=9., Close=11., Volume=100), index=days)
    cache.save("AAA", bars, "sample")
    db = cache.conn
    steps = 0
    statements = []

    def count():
        nonlocal steps
        steps += 1
        return 0

    db.set_trace_callback(statements.append)
    db.set_progress_handler(count, 1)
    try:
        bounds = cache.date_range("AAA")
    finally:
        db.set_progress_handler(None, 0)
        db.set_trace_callback(None)
    assert bounds == (days[0].date().isoformat(), days[-1].date().isoformat())
    print(f"10,000 bars, date range: {steps} SQLite VM steps")
    for row in db.execute("EXPLAIN QUERY PLAN " + statements[-1]):
        print(" ", row[-1])

    before = db.total_changes
    saved = cache.save("AAA", bars, "sample")
    assert saved == len(days)
    print(f"Unchanged refresh: {db.total_changes - before} row changes")


def measure_signals(cache):
    day = date.today().isoformat()
    rows = [
        dict(scan_date=day, symbol=f"S{i:03}", strategy=f"strategy{j}", bar_date=day,
             signal=1, price=10., atr=1., indicators='{"_action":"open_long"}')
        for i in range(50) for j in range(10)
    ]
    sql = []
    cache.conn.set_trace_callback(sql.append)
    try:
        saved = cache.save_archive(day, rows, {}, {}, {})
    finally:
        cache.conn.set_trace_callback(None)
    assert saved and len(cache.query_signals()) == 500
    writes = sum("signal_history" in s and s.lstrip().startswith(("INSERT", "DELETE")) for s in sql)
    print(f"500 signals: {writes} signal_history write statements")
    with patch.object(json, "loads", wraps=json.loads) as decode:
        page = build_signal_history(cache, 7, None, "strategy0", None, True, limit=10)
    assert page["event_count"] == 50 and len(page["items"]) == 10
    print(f"One strategy, 50 events, first 10 displayed: {decode.call_count} JSON decodes")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, closing(CacheManager(Path(tmp) / "sample.db")) as cache:
        measure_prices(cache)
        measure_signals(cache)
