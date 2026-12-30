from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, timedelta
from threading import Barrier
from unittest.mock import Mock

import pandas as pd
import pytest

from api.routes import today as routes
from api.services import today
from api.services.today_load import today_load
from tests.web.support import _Provider, _config


DAY = date(2024, 2, 23)


def test_concurrent_home_sections_share_only_read_work(monkeypatch):
    source = _Provider()
    config = _config()
    cache = Mock()
    cache.load_risk_state_many.return_value = {}
    cache.load_previous_risk_snapshot.return_value = None
    # Hold all four handlers inside the same load without timing assumptions.
    entered = Barrier(4, timeout=10)
    @contextmanager
    def simultaneous(*args):
        with today_load(*args) as load:
            entered.wait()
            yield load

    monkeypatch.setattr(routes, "today_load", simultaneous)
    scan = Mock(wraps=routes.build_signals)
    market = Mock(wraps=routes.build_market_state)
    positions = Mock(wraps=today.compute_hypothetical_positions)
    monkeypatch.setattr(routes, "build_signals", scan)
    monkeypatch.setattr(routes, "build_market_state", market)
    monkeypatch.setattr(today, "compute_hypothetical_positions", positions)
    with ThreadPoolExecutor(4) as pool:
        summary = pool.submit(routes.decision_summary, DAY, config, source, cache)
        signals = pool.submit(routes.signals, DAY, config, source)
        state = pool.submit(routes.market_state, DAY, config, source)
        watch = pool.submit(routes.position_watch, DAY, config, source)
        assert summary.result()["signals"] == signals.result()["items"]
        assert summary.result()["risk_level"] == state.result()["level"]
        assert watch.result()["items"]
    assert market.call_count == scan.call_count == positions.call_count == 1
    assert len(source.calls) == len(set(source.calls))
    cache.save_risk_snapshot.assert_not_called()


def test_refresh_date_config_source_and_completed_loads_are_isolated():
    source = _Provider()
    args = (_config(), DAY, source)
    with today_load("summary", *args) as first:
        with today_load("market", *args) as other:
            assert first is other
        for config, day, provider in [
            ({}, DAY, source), (_config(), DAY + timedelta(days=1), source),
            (_config(), DAY, _Provider()),
        ]:
            with today_load("signals", config, day, provider) as separate:
                assert separate is not first
        with today_load("summary", *args) as refresh:
            assert refresh is not first
    with today_load("positions", *args) as following:
        assert following is not first and following is not refresh


def test_frame_isolation_and_retry_after_failure():
    source = Mock()
    source.get_daily.side_effect = [ValueError("offline"), pd.DataFrame({"Close": [5.]})]
    args = ("SPY", "2024-01-01", "2024-02-23")
    with today_load("market", {}, DAY, source) as load:
        for _ in range(2):
            with pytest.raises(ValueError, match="offline"):
                load.get_daily(*args)
    with today_load("signals", {}, DAY, source) as load:
        frame = load.get_daily(*args)
        frame.iloc[0, 0] = 10
        assert load.get_daily(*args).iloc[0, 0] == 5
    assert source.get_daily.call_count == 2


def test_sections_share_one_dependency_snapshot_but_never_their_mutable_results():
    source = _Provider()

    def calculate(load):
        frame = load.get_daily("AAPL", "2023-01-01", "2024-03-01")
        value = frame.Close.iloc[-1]
        frame.iloc[-1, 3] = -1
        return {"value": value}

    for expected_calls in (1, 2):
        with today_load("summary", {}, DAY, source) as load:
            a = load.calculated("signals", lambda: calculate(load), bool)
            b = load.calculated("positions", lambda: calculate(load), bool)
            assert a == b and a["value"] > 0
            assert len(source.calls) == expected_calls
            signals = next(iter(load.history.results["signals"][1].values()))
            positions = next(iter(load.history.results["positions"][1].values()))
            assert signals is positions
            assert signals.Close.iloc[-1] == a["value"]
    source.frames["AAPL"].iloc[-1, 3] += 2
    assert signals.Close.iloc[-1] == a["value"]
