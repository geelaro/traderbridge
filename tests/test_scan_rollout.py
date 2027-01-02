"""Default scan rollout, causality and single-writer failure recovery."""
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from strategy import WeeklyMACD_KDJ
from strategy.actions import ReplayCache, ReplayError, latest_action, replay_actions
from strategy.daily_batch import scan_weekly
from strategy.signal_scanner import SignalScanner
from tests.conftest import make_ohlcv
from tests.project_workloads import Prices


@pytest.mark.parametrize("anchor", ["W-FRI", "W-WED"])
@pytest.mark.parametrize("use_stop", [True, False])
def test_weekly_mapping_does_not_peek_at_future_week(anchor, use_stop):
    frame = make_ohlcv(410, 75)
    frame = frame.drop(frame.index[100:108])
    strategy = WeeklyMACD_KDJ(use_atr_stop=use_stop, kdj_n=7, kdj_k=2, atr_period=21)
    source = Mock()
    source.get_daily.return_value = frame
    reference = SignalScanner(source, weekly_anchor=anchor, replay_backend="python")
    weekly = reference._fetch_weekly("DEMO", "2019-01-01", str(frame.index[-1].date()))
    expected = strategy.calculate_indicators(frame, weekly)
    expected_actions = replay_actions(strategy, expected)
    for end in (1, 2, 3, 33, 101, 191, len(frame)):
        bars = frame.iloc[:end]
        # Supply final weekly bars including weeks beyond the simulated cutoff.
        result = scan_weekly(bars, weekly, strategy, full=True)
        pd.testing.assert_frame_equal(result.frame(bars), expected.iloc[:end], check_exact=True)
        pd.testing.assert_frame_equal(
            pd.DataFrame(result.actions, columns=expected_actions.columns, index=bars.index),
            expected_actions.iloc[:end], check_exact=True, check_dtype=False)
        tail = scan_weekly(bars, weekly, strategy)
        assert result.latest() == tail.latest() == latest_action(strategy, expected.iloc[:end])
        pd.testing.assert_frame_equal(tail.frame(bars.tail(1)), expected.iloc[[end-1]],
                                      check_exact=True, check_freq=False)


def config(source):
    return dict(watchlist=[dict(symbol=s, active="weekly_macd_kdj",
                                monitor=["daily_macd_kdj", "turtle_trading", "weekly_macd"],
                                params=dict(kdj_n=7))
                           for s in source.frames])


def test_default_and_manual_override_with_preview_and_orphans():
    source = Prices(3)
    watch = config(source)
    watch["watchlist"].pop()
    orphan = [dict(symbol="S2", strategy="daily_macd_kdj")]
    cutoff = source.frames["S0"].index[-9].date().isoformat()
    calls = []

    def preview(s, bars, state):
        calls.append((s.params, bars, state))
        return [state["action"]]

    scanner = SignalScanner(source, preview=preview)
    expected = scanner.scan({**watch, "scanner": {"backend": "python"}}, cutoff, orphan)
    assert scanner.native_rows == 0
    reference = calls.copy()
    calls.clear()
    assert scanner.scan(watch, cutoff, orphan) == expected
    assert scanner.native_rows == 7 and scanner.fallback_reason is None
    assert len(calls) == len(reference) == len(expected) == 9
    for (p, a, state), (q, b, other) in zip(calls, reference, strict=True):
        assert p == q and state == other
        pd.testing.assert_frame_equal(a, b, check_exact=True)
    actual = scanner.scan(watch, cutoff, orphan, monitors=False)
    assert scanner.native_rows == 3
    assert actual == SignalScanner(source, replay_backend="python", preview=preview).scan(
        watch, cutoff, orphan, monitors=False)
    scanner.replay_cache = ReplayCache()
    assert scanner.scan(watch, cutoff, orphan) == expected
    assert scanner.native_rows == 0
    with pytest.raises(ValueError, match="backend"):
        scanner.scan({**watch, "scanner": {"backend": "typo"}}, cutoff)


@pytest.mark.parametrize("core", [None, SimpleNamespace(API_VERSION=1, __version__="0.30.0",
                                                       close_replay=lambda: None)])
def test_missing_or_stale_extension_is_recoverable(monkeypatch, core):
    source = Prices(2)
    watch = config(source)
    expected = SignalScanner(source, replay_backend="python").scan(watch, source.end)
    monkeypatch.setitem(sys.modules, "pios_core", core)
    scanner = SignalScanner(source)
    assert scanner.scan(watch, source.end) == expected
    assert scanner.native_rows == 0 and scanner.fallback_reason
    with pytest.raises(ReplayError):
        SignalScanner(source, indicator_backend="rust", replay_backend="rust")


def test_error_mid_scan_recomputes_current_symbol_without_repeating_side_effects(monkeypatch):
    import pios_core
    import strategy.signal_scanner as module
    source = Prices(3)
    watch = config(source)
    reference_cache = Mock()
    expected = SignalScanner(source, cache=reference_cache, replay_backend="python").scan(
        watch, source.end)
    writes = Mock()
    scanner = SignalScanner(source, cache=writes)
    native = pios_core.scan_daily
    calls = 0

    def broken(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 4:  # second symbol, weekly calculation after daily batch
            raise RuntimeError("simulated native failure")
        return native(**kwargs)

    warning = Mock()
    monkeypatch.setattr(module.logger, "warning", warning)
    with monkeypatch.context() as patch:
        patch.setattr(pios_core, "scan_daily", broken)
        assert scanner.scan(watch, source.end) == expected
    assert scanner.native_rows == 3 and calls == 4
    assert "simulated native failure" in scanner.fallback_reason
    assert warning.call_count == 1
    assert writes.save_signal.call_args_list == reference_cache.save_signal.call_args_list
    assert writes.save_signal.call_count == len(expected) == 12
    assert scanner.scan(watch, source.end) == expected
    assert scanner.native_rows == 9 and scanner.fallback_reason is None


def test_incompatible_prices_recover_in_python():
    source = Prices(1)
    source.frames["S0"] = source.frames["S0"].astype({"Close": np.float32})
    watch = config(source)
    scanner = SignalScanner(source)
    assert scanner.scan(watch, source.end) == SignalScanner(
        source, replay_backend="python").scan(watch, source.end)
    assert "float64" in scanner.fallback_reason
