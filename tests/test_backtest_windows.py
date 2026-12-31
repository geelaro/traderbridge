"""Window boundaries in the single-symbol, training and out-of-sample paths."""
from unittest.mock import patch

import pandas as pd
import pytest

from data import DataProvider
from engine import optimize
from engine.trader import BacktestEngine, run_backtest
from strategy.weekly_macd import WeeklyMACD, WeeklyMACDParams
from tests.conftest import make_ohlcv


def test_single_backtest_trims_daily_input_and_incomplete_week(ohlcv):
    start, end = "2020-02-03", "2020-12-16"  # Wednesday
    with patch.object(DataProvider, "get_daily", return_value=ohlcv):
        result, signals = run_backtest("TEST", start, end, strategy_cls=WeeklyMACD)
    expected = WeeklyMACD().calculate_indicators(ohlcv.loc[start:end]).loc[:end]
    pd.testing.assert_frame_equal(signals, expected)
    assert result.equity_curve.index[-1] == pd.Timestamp("2020-12-11")


def test_grid_cannot_train_on_unrequested_prices(ohlcv, monkeypatch):
    monkeypatch.setattr(WeeklyMACDParams, "grid", {"macd_slow": [21, 26]})
    start, end = "2020-02-03", "2020-12-16"
    seen = []
    original = BacktestEngine.run

    def record(self, strategy, frame):
        seen.append((frame.index[0], frame.index[-1]))
        return original(self, strategy, frame)

    monkeypatch.setattr(BacktestEngine, "run", record)
    with patch.object(DataProvider, "get_daily", return_value=ohlcv):
        assert len(optimize.grid_search("weekly_macd", "TEST", start, end)) == 2
    assert seen == [(pd.Timestamp("2020-02-07"), pd.Timestamp("2020-12-11"))] * 2


def test_walk_forward_shares_one_snapshot_but_isolates_each_window(monkeypatch):
    monkeypatch.setattr(WeeklyMACDParams, "grid", {"macd_slow": [21]})
    bars = make_ohlcv(1100)
    seen = []
    original = WeeklyMACD.calculate_indicators

    def record(self, frame):
        seen.append((frame.index[0].date().isoformat(), frame.index[-1].date().isoformat()))
        return original(self, frame)

    monkeypatch.setattr(WeeklyMACD, "calculate_indicators", record)
    with patch.object(DataProvider, "get_daily", return_value=bars) as fetch:
        result = optimize.walk_forward("weekly_macd", "TEST", "2020-01-01", "2023-06-01", 1, 1)
    fetch.assert_called_once_with("TEST", start="2020-01-01", end="2023-01-01")
    assert len(result["windows"]) == 2
    assert seen == [("2020-01-01", "2021-01-01"), ("2021-01-04", "2021-12-31"),
                    ("2021-01-01", "2021-12-31"), ("2022-01-03", "2022-12-30")]


def test_no_complete_window_does_not_read_prices():
    with patch.object(DataProvider, "get_daily") as fetch:
        assert optimize.walk_forward("weekly_macd", "TEST", "2020-01-01", "2021-01-01") == {"windows": []}
    fetch.assert_not_called()


@pytest.mark.parametrize("train,test", [(0, 1), (1, 0), (-1, 2), (1, -1)])
def test_invalid_stride_cannot_loop_or_fetch(train, test):
    with patch.object(DataProvider, "get_daily") as fetch:
        with pytest.raises(ValueError, match="positive integers"):
            optimize.walk_forward("weekly_macd", "TEST", train_years=train, test_years=test)
    fetch.assert_not_called()


def test_leap_day_anniversaries_do_not_repeat_test_dates():
    windows = list(optimize._rolling_windows("2020-02-29", "2025-02-28", 3, 1))
    assert windows[0][1].end == windows[1][0].end == "2024-02-29"
    assert windows[1][1].start == "2024-03-01"


def test_out_of_order_dates_cannot_enter_backtest(ohlcv):
    with patch.object(DataProvider, "get_daily", return_value=ohlcv.iloc[::-1]):
        with pytest.raises(ValueError, match="unique and increasing"):
            run_backtest("TEST")


def test_spy_grid_shares_each_warmup_and_retries_failed_history_next_window(monkeypatch, ohlcv):
    from strategy.spy_ma_breakout import SPYMABreakoutParams

    monkeypatch.setattr(SPYMABreakoutParams, "grid", {
        "ma_period": [60, 120], "high_period": [10, 20], "take_profit_atr_mult": [2., 3.],
    })
    requests = []

    def fetch(symbol, start, end):
        if symbol == "SPY":
            requests.append((start, end))
            if len(requests) == 1:
                raise RuntimeError("offline")
        return ohlcv

    with patch.object(DataProvider, "get_daily", side_effect=fetch):
        for i in (1, 2):
            rows = optimize.grid_search("spy_ma_breakout", "TEST", "2020-01-01", "2020-12-16")
            assert len(rows) == 8
            assert requests == [("2019-09-03", "2020-12-16"), ("2019-05-06", "2020-12-16")] * i
            if i == 1:
                assert all(row.trades == 0 for row in rows if row.params["ma_period"] == 60)


@pytest.mark.parametrize("name", sorted(optimize._STRATEGY_MAP))
def test_appending_future_prices_never_rewrites_completed_signals(name, ohlcv):
    """Check all registered default strategies at midweek and week close."""
    strategy_cls = optimize._STRATEGY_MAP[name]
    with patch.object(DataProvider, "get_daily", return_value=ohlcv):
        full = strategy_cls().calculate_indicators(ohlcv.copy())
        for cutoff in ("2020-12-16", "2020-12-18"):
            prefix = strategy_cls().calculate_indicators(ohlcv.loc[:cutoff].copy())
            closed = prefix.loc[:cutoff]
            assert len(closed) > strategy_cls().min_bars
            pd.testing.assert_frame_equal(closed, full.loc[:cutoff], check_exact=True)
