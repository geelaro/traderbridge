from datetime import date
from unittest.mock import Mock

import pandas as pd

from api.routes import today as routes
from api.services import today
from strategy.actions import ReplayCache, replay_actions
from tests.web.support import _Provider, _config


def test_unchanged_refresh_reuses_work_but_checks_prices_and_config(monkeypatch):
    day, source, config = date(2024, 2, 23), _Provider(), _config()
    scan = Mock(wraps=routes.build_signals)
    positions = Mock(wraps=today.compute_hypothetical_positions)
    monkeypatch.setattr(routes, "build_signals", scan)
    monkeypatch.setattr(today, "compute_hypothetical_positions", positions)

    def refresh():
        return routes.signals(day, config, source), routes.position_watch(day, config, source)

    initial = refresh()
    calls = len(source.calls)
    assert refresh() == initial
    assert len(source.calls) > calls
    assert scan.call_count == positions.call_count == 1
    source.frames["AAPL"].iloc[-1, 3] += 2
    changed = refresh()
    assert scan.call_count == positions.call_count == 2
    assert changed[0] == today.build_signals(config, day, source)
    assert changed[1] == today.build_positions(config, day, source)
    config["watchlist"][0]["name"] = "AAPL"
    refresh()
    assert scan.call_count == 3


def test_replay_append_revision_and_history_replacement():
    visited = []

    class Strategy:
        min_bars = 0
        long_only = False
        exits = 0

        def entry_signal(self, frame, i):
            visited.append(i)
            return int(frame["Signal"].iloc[i])

        def check_exit(self, frame, i, entry_price, highest, **kwargs):
            visited.append(i)
            self.exits += 1
            return self.exits % 2 == 0 or frame["Close"].iloc[i] < 2, "exit"

    df = pd.DataFrame({"Close": [4., 5., 6., 5., 4., 3.], "Signal": [1, 0, 0, -1, 0, 0]})
    cache = ReplayCache()

    def check(frame, expected):
        full = replay_actions(Strategy(), frame).iloc[-1].to_dict()
        visited.clear()
        result = cache.latest("symbol", Strategy(), frame)
        assert visited == expected
        if pd.isna(full["entry_index"]):
            full["entry_index"] = None
        assert result == full

    check(df.iloc[:4], [0, 1, 2, 3])
    check(df.iloc[:4], [])
    check(df.iloc[:5], [4])
    df.loc[4, "Close"] = 1.
    check(df.iloc[:5], [4])
    check(df, [5])
    df.loc[1, "Signal"] = 1
    check(df, list(range(6)))
    check(df.iloc[1:], list(range(5)))
