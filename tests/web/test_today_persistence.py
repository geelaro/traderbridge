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
