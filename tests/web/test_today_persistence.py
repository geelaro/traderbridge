import json
from datetime import date
from unittest.mock import Mock

from api.services.today_load import today_load
from api.services.today_store import TodayStore
from tests.web.support import _Provider


def test_restart_rechecks_data_config_and_corruption(tmp_path):
    store = TodayStore(tmp_path / "sample.db")
    compute = Mock(return_value={"ok": True})

    def read(config=1, correction=0):
        provider = _Provider()
        provider.today_store = store
        provider.frames["AAPL"].iloc[5, 1] += correction
        with today_load("positions", {"v": config}, date.today(), provider) as load:
            def run():
                load.get_daily("AAPL", "2023-01-01", "2024-03-01")
                return compute()
            assert load.calculated("positions", run, bool) == {"ok": True}

    read()
    read()
    assert compute.call_count == 1
    read(correction=2)
    assert compute.call_count == 2
    read(config=2, correction=2)
    assert compute.call_count == 3
    (store.directory / "positions.json").write_bytes(b"truncated")
    read(config=2, correction=2)
    assert compute.call_count == 4


def test_slow_earlier_refresh_cannot_replace_newer_result_in_memory_or_on_disk(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    source = _Provider()
    source.today_store = TodayStore(tmp_path / "late.db")
    entered, release = Event(), Event()
    calls = []

    def read(provider, slow=False):
        with today_load("positions", {}, date.today(), provider) as load:
            def compute():
                bars = load.get_daily("AAPL", "2023-01-01", "2024-03-01")
                value = float(bars["Close"].iloc[-1])
                calls.append(value)
                if slow:
                    entered.set()
                    assert release.wait(10)
                return {"last": value}
            return load.calculated("positions", compute, bool)

    with ThreadPoolExecutor(1) as pool:
        old = pool.submit(read, source, True)
        assert entered.wait(10)
        try:
            source.frames["AAPL"].iloc[-1, 3] += 2
            newer = read(source)
        finally:
            release.set()
        assert old.result(timeout=10)["last"] + 2 == newer["last"]

    restarted = _Provider()
    restarted.frames["AAPL"].iloc[-1, 3] += 2
    restarted.today_store = source.today_store
    assert read(restarted) == read(source) == newer
    assert len(calls) == 2
