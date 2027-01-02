"""Differential tests for close-only actions, independent of next-open fills."""
from copy import deepcopy
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from strategy import DailyMACD_KDJ, TurtleTrading, WeeklyMACD_KDJ, actions
from strategy.signal_scanner import SignalScanner
from tests.conftest import make_ohlcv
from tests.project_workloads import Prices


def reference(strategy, frame):
    state = actions._State(deepcopy(strategy))
    rows = []
    actions._run(frame, 0, state, rows, optimize=False)
    return rows, state.strategy


def compare(strategy, frame):
    rows, _ = reference(strategy, frame)
    expected = pd.DataFrame(rows, index=frame.index, columns=actions._FIELDS)
    for backend in ("python", "rust"):
        table = actions.replay_actions(strategy, frame, backend=backend)
        pd.testing.assert_frame_equal(table, expected, check_exact=True)
        if rows:
            assert actions.latest_action(strategy, frame, backend=backend) == rows[-1]
        else:
            with pytest.raises(ValueError, match="at least one bar"):
                actions.latest_action(strategy, frame, backend=backend)
    return rows


@pytest.mark.parametrize("seed", range(42, 62))
@pytest.mark.parametrize("strategy", [DailyMACD_KDJ(), TurtleTrading()])
def test_full_table_and_latest_on_distinct_histories(seed, strategy):
    frame = strategy.calculate_indicators(make_ohlcv(2000, seed))
    before = deepcopy(vars(strategy))
    compare(strategy, frame)
    assert vars(strategy) == before


@pytest.mark.parametrize("strategy", [
    DailyMACD_KDJ(use_atr_stop=False), DailyMACD_KDJ(trail_atr_mult=2.5),
    TurtleTrading(long_period=30, trend_filter=False, trail_atr_mult=1.5),
])
def test_prefixes_invalid_prices_and_checkpoint_restore(strategy):
    bars = strategy.calculate_indicators(make_ohlcv(161, 57))
    bars.loc[bars.index[60:65], "Close"] = [np.nan, 0, -1, np.inf, -np.inf]
    bars.loc[bars.index[89:92], ["ATR", "High", "Low"]] = np.nan
    cache = actions.ReplayCache()
    key = ("signals", "test", strategy._strategy_name)
    compare(strategy, bars.iloc[:0])
    for end in range(1, len(bars) + 1):
        frame = bars.iloc[:end]
        rows, state = reference(strategy, frame)
        assert actions.latest_action(strategy, frame) == rows[-1]
        assert actions.latest_action(strategy, frame, backend="rust") == rows[-1]
        assert cache.latest(key, strategy, frame) == rows[-1]
        if isinstance(strategy, TurtleTrading):
            trail = actions._native(strategy, frame, False)[1]
            if state._cur_entry_date is None:
                assert trail is None
            else:
                assert trail[0] == frame.index.get_loc(state._cur_entry_date)
                np.testing.assert_equal(trail[1:], (state._cur_entry_atr, state._cur_highest_high,
                                                    state._cur_lowest_low))
        if end == 115:
            saved = cache.snapshot("signals")
            cache = actions.ReplayCache()
            cache.restore(saved)
    compare(strategy, bars)
    bars.loc[bars.index[-1], "Close"] += 10
    assert cache.latest(key, strategy, bars) == compare(strategy, bars)[-1]
    bars.loc[bars.index[75], "Signal"] = -1
    bars.loc[bars.index[75], "Close"] = 0
    assert cache.latest(key, strategy, bars) == compare(strategy, bars)[-1]


def test_turtle_both_sides_entries_invalid_extremes_and_exact_stop():
    strategy = TurtleTrading(trail_atr_mult=2)
    n = strategy.min_bars
    bars = pd.DataFrame(dict(Close=100., High=100., Low=100., ATR=1., Signal=0),
                        index=pd.bdate_range("2022-01-01", periods=n+7))
    bars.loc[bars.index[n:], "Signal"] = [1, 1, -1, -1, -1, 1, 1]
    bars.loc[bars.index[n], "ATR"] = 20.
    bars.loc[bars.index[n+1], ["Close", "High"]] = [np.nan, 999.]
    bars.loc[bars.index[n+2], "High"] = 102.
    bars.loc[bars.index[n+3], ["Low", "ATR"]] = [98., 50.]
    rows = compare(strategy, bars)[n:]
    assert [r["action"] for r in rows] == [
        "open_long", None, "close_long", "open_short", "close_short", "open_long", "hold"]
    assert rows[1]["entry_index"] == n
    assert rows[4]["action_reason"] == "移动止损(空)"


def test_macd_stop_wins_over_cross_and_ignores_short_entry():
    strategy = DailyMACD_KDJ(trail_atr_mult=2)
    n = strategy.min_bars
    bars = pd.DataFrame(dict(Close=[100.] * (n+4), ATR=1., Signal=-1))
    bars.loc[n+1:n+2, "Signal"] = 1
    bars.loc[n+2, "Close"] = 102.
    rows = compare(strategy, bars)
    assert rows[n]["action"] == "hold"
    assert rows[n+2]["entry_index"] == n+1
    assert rows[n+3]["action_reason"] == "移动止损"
    assert compare(DailyMACD_KDJ(use_atr_stop=False), bars)[-1]["action_reason"] == "卖出信号"


def test_custom_callbacks_receive_dataframe_and_never_use_native():
    bars = DailyMACD_KDJ().calculate_indicators(make_ohlcv())
    strategy = DailyMACD_KDJ()
    strategy.entry_signal = lambda frame, i: int(isinstance(frame, pd.DataFrame))
    strategy.check_exit = lambda frame, *a, **k: (True, frame.iloc[0].name.isoformat())
    assert actions.latest_action(strategy, bars) == reference(strategy, bars)[0][-1]
    for unsupported in (strategy, WeeklyMACD_KDJ()):
        with pytest.raises(actions.ReplayError):
            actions.latest_action(unsupported, bars, backend="rust")


@pytest.mark.parametrize("core", [None, SimpleNamespace(API_VERSION=1, __version__="0.29.0"),
                                  SimpleNamespace(API_VERSION=2, __version__="0.30.0")])
def test_missing_or_wrong_extension_leaves_default_replay_usable(monkeypatch, core):
    monkeypatch.setitem(sys.modules, "pios_core", core)
    strategy = DailyMACD_KDJ()
    frame = strategy.calculate_indicators(make_ohlcv())
    with pytest.raises(actions.ReplayError):
        actions.latest_action(strategy, frame, backend="rust")
    assert actions.latest_action(strategy, frame) == reference(strategy, frame)[0][-1]


def test_native_contract_and_scan_error_propagation(monkeypatch):
    import pios_core as core
    args = dict(strategy="daily_macd_kdj", minimum=1, multiple=2., close=[1., 2.],
                signal=[1, -1], atr=[1., 1.], full=True)
    for bad in (dict(strategy="other"), dict(signal=[1]), dict(signal=[1, 2]),
                dict(strategy="turtle_trading"), dict(multiple=np.nan)):
        with pytest.raises(ValueError):
            core.close_replay(**{**args, **bad})

    source = Prices(3)
    config = dict(watchlist=[dict(symbol=s, active="daily_macd_kdj",
                                  monitor=["turtle_trading", "weekly_macd"]) for s in source.frames])
    expected = SignalScanner(source).scan(config, source.end)
    scanner = SignalScanner(source, replay_backend="rust")
    assert scanner.scan(config, source.end) == expected
    assert len(expected) == 9
    with pytest.raises(actions.ReplayError, match="read-only"):
        SignalScanner(source, cache=object(), replay_backend="rust").scan(config, source.end)
    monkeypatch.setattr(core, "close_replay", lambda **kw: ([], None))
    with pytest.raises(actions.ReplayError, match="incomplete"):
        scanner.scan(config, source.end)
    scanner.replay_cache = actions.ReplayCache()
    with pytest.raises(actions.ReplayError, match="Incremental"):
        scanner.scan(config, source.end)
    assert SignalScanner(source).scan(config, source.end) == expected
