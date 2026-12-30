"""Deterministic shutdown checks. No broker, external requests or real sleeping."""
import asyncio
from datetime import date
from threading import Event
from unittest.mock import Mock

import pandas as pd
import pytest

from api import archive_scheduler, main, today_warmup
from api.services.today_load import today_load


def test_shutdown_signals_both_workers_before_waiting(monkeypatch):
    monkeypatch.setenv("TRADERBRIDGE_DAILY_ARCHIVE", "1")
    monkeypatch.setenv("TRADERBRIDGE_TODAY_WARMUP", "1")
    monkeypatch.delenv("TRADERBRIDGE_SANDBOX", raising=False)
    active, warming, done = Event(), Event(), Event()

    def supervisor(stop):
        active.set()
        if stop.wait(5):
            done.set()

    def warm(stop):
        warming.set()
        assert stop.wait(5)
        assert done.wait(5)

    monkeypatch.setattr(archive_scheduler, "supervise", supervisor)
    monkeypatch.setattr(main, "warm_today", warm)

    async def exercise():
        async with main.lifespan(main.app):
            assert await asyncio.to_thread(active.wait, 5)
            assert await asyncio.to_thread(warming.wait, 5)
        assert done.is_set()

    asyncio.run(exercise())


def test_shutdown_stops_new_warmup_reads_without_publishing_partial_scan(monkeypatch):
    stop = Event()
    source = Mock(today_store=None)
    config = {"watchlist": []}

    def fetch(*args, **kwargs):
        stop.set()
        return pd.DataFrame({"Close": [10.]})

    def scan(config, day, load):
        load.get_daily("FIRST", "start", "end")
        load.get_daily("NEXT", "start", "end")
        return dict(scan_count=0, errors=[], missing_symbols=[], alerts_unavailable=[])

    source.get_daily.side_effect = fetch
    monkeypatch.setattr(today_warmup, "get_config", lambda: config)
    monkeypatch.setattr(today_warmup, "get_provider", lambda: source)
    monkeypatch.setattr(today_warmup, "build_signals", scan)
    monkeypatch.setattr(today_warmup, "position_rows", lambda *args: [])
    monkeypatch.setattr(today_warmup, "cnn_fear_greed", lambda *args: None)
    monkeypatch.setattr(today_warmup, "build_market_state", lambda *args: {})
    today_warmup.warm_today(stop)
    assert source.get_daily.call_count == 1
    with today_load("signals", config, date.today(), source) as load:
        assert "signals" not in load.history.results
        assert load.get_daily("NEXT", "start", "end").Close.iloc[0] == 10


def test_stopping_warmup_cannot_cancel_an_interactive_reader():
    stop = Event()
    source = Mock(today_store=None)
    source.get_daily.return_value = pd.DataFrame({"Close": [20.]})
    args = ({}, date.today(), source)
    with today_load("warmup", *args, stop=stop) as warm:
        with today_load("summary", *args) as reader:
            assert reader is warm
            stop.set()
            assert reader.get_daily("A", "start", "end").Close.iloc[0] == 20
            with today_load("signals", *args) as new:
                assert new is not warm
        with pytest.raises(asyncio.CancelledError):
            warm.get_daily("B", "start", "end")
    assert source.get_daily.call_count == 1


def test_cancelled_before_start_does_not_initialize_market_data(monkeypatch):
    stop = Event()
    stop.set()
    provider = Mock()
    monkeypatch.setattr(today_warmup, "get_provider", provider)
    today_warmup.warm_today(stop)
    provider.assert_not_called()


def test_shutdown_after_last_read_skips_checkpoint():
    stop = Event()
    source = Mock(today_store=None)
    source.get_daily.return_value = pd.DataFrame({"Close": [20.]})
    with today_load("warmup", {}, date.today(), source, stop=stop) as load:
        def compute():
            load.get_daily("A", "start", "end")
            stop.set()
            return "done"

        with pytest.raises(asyncio.CancelledError):
            load.calculated("positions", compute, lambda value: True)
        assert "positions" not in load.history.results
