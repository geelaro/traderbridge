"""Exact comparison with the public strategy and P0 replay paths."""
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from strategy import DailyMACD_KDJ, TurtleTrading, WeeklyMACD_KDJ, daily_batch
from strategy.actions import ReplayCache, ReplayError, latest_action, replay_actions
from strategy.daily_batch import python_frame, scan_daily
from strategy.signal_scanner import SignalScanner
from tests.conftest import make_ohlcv
from tests.project_workloads import Prices


def compare(bars, strategies):
    baseline = bars.copy()
    atrs = {}
    complete = scan_daily(bars, strategies, full=True)
    last = scan_daily(bars, strategies)
    for strategy, output, tail in zip(strategies, complete, last, strict=True):
        expected = strategy.calculate_indicators(bars)
        py = python_frame(strategy, bars, None, atrs)
        pd.testing.assert_frame_equal(py, expected, check_exact=True)
        pd.testing.assert_frame_equal(output.frame(bars), expected, check_exact=True)
        pd.testing.assert_frame_equal(tail.frame(bars.tail(1)), expected.tail(1), check_exact=True)
        replay = replay_actions(strategy, expected)
        result = pd.DataFrame(output.actions, columns=replay.columns, index=bars.index)
        pd.testing.assert_frame_equal(result, replay, check_exact=True)
        assert tail.latest() == output.latest() == latest_action(strategy, expected)
        assert getattr(strategy, "_cur_entry_date", None) is None
    pd.testing.assert_frame_equal(bars, baseline, check_exact=True)
    return complete


@pytest.mark.parametrize("seed", range(42, 62))
def test_twenty_histories(seed):
    compare(make_ohlcv(2000, seed), [DailyMACD_KDJ(), TurtleTrading()])


def variants():
    return [
        TurtleTrading(short_period=10, long_period=30, channel_period=12, trend_filter=False,
                      trail_atr_mult=1.75, atr_period=21),
        DailyMACD_KDJ(macd_fast=8, macd_slow=21, macd_signal=7, kdj_k=7, kdj_d=5,
                      atr_period=21, trail_atr_mult=1.5),
        DailyMACD_KDJ(kdj_n=14, kdj_k=2, use_atr_stop=False, atr_period=11),
        TurtleTrading(channel_period=10, trend_filter_bars=25),
    ]


@pytest.mark.parametrize("size", [1, 9, 31, 55, 300])
def test_parameters_and_warmup(size):
    compare(make_ohlcv(size), variants())


@pytest.mark.parametrize("kind", ["flat", "gaps", "invalid", "plateau"])
def test_edge_cases(kind):
    bars = make_ohlcv(330)
    if kind == "flat":
        bars[["High", "Low", "Close"]] = 10.
    elif kind == "gaps":
        bars.loc[bars.index[:3], "Close"] = np.nan
        bars.loc[bars.index[90:96], "High"] = np.nan
        bars.loc[bars.index[156], "Low"] = np.nan
        bars.loc[bars.index[210:214], ["High", "Low", "Close"]] = np.nan
    elif kind == "invalid":
        bars.loc[bars.index[85:89], "Close"] = [-1., 0., np.inf, -np.inf]
    else:
        bars.loc[bars.index[90:230], ["High", "Low", "Close"]] = 101.
    with np.errstate(invalid="ignore"):
        compare(bars, variants())


def test_prefixes_are_causal():
    bars = make_ohlcv(320, 62)
    group = variants()
    full = scan_daily(bars, group, full=True)
    for n in (1, 11, 59, 109, 270):
        prefix = bars.iloc[:n]
        for past, all_rows in zip(scan_daily(prefix, group, full=True), full, strict=True):
            pd.testing.assert_frame_equal(past.frame(prefix), all_rows.frame(bars).iloc[:n],
                                          check_exact=True)
            assert past.actions == all_rows.actions[:n]


def fused(provider, **kwargs):
    return SignalScanner(provider, indicator_backend="rust", replay_backend="rust", **kwargs)


def test_scanner_order_cutoff_preview_and_mixed_rules(monkeypatch):
    import pios_core
    native = Mock(wraps=pios_core.scan_daily)
    monkeypatch.setattr(pios_core, "scan_daily", native)
    frame = make_ohlcv(600)
    frame["feature"] = 9.12345678
    frame["ATR"] = -1.
    source = Mock()
    source.get_daily.return_value = frame  # deliberately includes future prices
    cutoff = frame.index[499].date().isoformat()
    config = dict(watchlist=[dict(symbol="A", active="turtle_trading",
                                  params=dict(atr_period=11, trend_filter=False),
                                  monitor=["weekly_macd", "daily_macd_kdj", "turtle_trading"])],
                  strategy=dict(daily_macd_kdj=dict(kdj_n=7, macd_fast=10),
                                turtle_trading=dict(short_period=16, atr_period=9)))
    orphan = [dict(symbol="B", strategy="daily_macd_kdj")]

    def run(factory):
        calls = []

        def preview(s, df, action):
            calls.append((s.params, df, action))
            return [action["action"]]

        rows = factory(source, preview=preview).scan(config, cutoff, orphan_positions=orphan)
        return rows, calls

    expected, py = run(lambda source, **kw: SignalScanner(source, replay_backend="python", **kw))
    actual, rs = run(fused)
    assert len(actual) == len(rs) == 5
    assert actual == expected
    for (params, frame, action), (other, table, state) in zip(py, rs, strict=True):
        assert params == other and state == action
        pd.testing.assert_frame_equal(table, frame, check_exact=True)
    assert [len(c.kwargs["requests"]) for c in native.call_args_list] == [3, 1]
    assert all(len(c.kwargs["close"]) == 500 for c in native.call_args_list)
    assert all(c.kwargs["full"] for c in native.call_args_list)
    without = fused(source).scan(config, cutoff, orphan_positions=orphan)
    assert without == SignalScanner(source, replay_backend="python").scan(config, cutoff, orphan_positions=orphan)
    assert not native.call_args.kwargs["full"]


def test_scan_reuses_atr_per_symbol_and_period_only(monkeypatch):
    calculate = Mock(wraps=daily_batch._atr)
    monkeypatch.setattr(daily_batch, "_atr", calculate)
    source = Prices(2)
    config = dict(watchlist=[dict(symbol=s, active="daily_macd_kdj", monitor=["turtle_trading"])
                             for s in source.frames])
    scanner = SignalScanner(source, replay_backend="python")
    assert len(scanner.scan(config, source.end)) == 4
    assert calculate.call_count == 2
    config["strategy"] = dict(turtle_trading=dict(atr_period=15))
    assert scanner.scan(config, source.end) == fused(source).scan(config, source.end)
    assert calculate.call_count == 6


def test_native_errors_are_explicit_and_default_remains_available(monkeypatch):
    import pios_core
    source = Prices(1)
    config = dict(watchlist=[dict(symbol="S0", active="daily_macd_kdj")])
    with pytest.raises(ValueError):
        SignalScanner(source, indicator_backend="rust")
    with pytest.raises(ReplayError, match="read-only"):
        fused(source, cache=Mock()).scan(config, source.end)
    scanner = fused(source)
    scanner.replay_cache = ReplayCache()
    with pytest.raises(ReplayError, match="Incremental"):
        scanner.scan(config, source.end)
    with pytest.raises(ValueError):
        pios_core.scan_daily(close=[1.], high=[], low=[1.], requests=[])
    bars = source.frames["S0"]
    for bad in (bars.iloc[:0], bars.astype({"Close": "float32"}), pd.concat([bars, bars])):
        with pytest.raises(ReplayError):
            scan_daily(bad, [TurtleTrading()])
    for rule in (WeeklyMACD_KDJ(), DailyMACD_KDJ(kdj_k=0), TurtleTrading(trend_filter_bars=-1)):
        with pytest.raises(ReplayError):
            scan_daily(bars, [rule])
    monkeypatch.setattr(pios_core, "scan_daily", lambda **kw: [])
    with pytest.raises(ReplayError):
        fused(source).scan(config, source.end)
    for core in (None, SimpleNamespace(API_VERSION=1, __version__="0.30.0", close_replay=lambda: None)):
        monkeypatch.setitem(sys.modules, "pios_core", core)
        with pytest.raises(ReplayError):
            fused(source)
        assert len(SignalScanner(source).scan(config, source.end)) == 1
