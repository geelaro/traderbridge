"""Strategy previews must follow the replay, not infer direction from a raw indicator."""

from unittest.mock import Mock

import pandas as pd
import pytest

from analysis.strategy_alerts import strategy_alerts
from api.services.today import build_signals
from strategy import (
    ATRBreakout, DailyMACD_KDJ, DonchianBreakout, RSI2MeanReversion,
    SPYMABreakout, TrendFollower, TurtleTrading, WeeklyMACD, WeeklyMACD_KDJ,
)
from strategy.actions import replay_actions


def bars(*prices):
    close = [100.] * 80 + list(prices)
    df = pd.DataFrame({"Open": 100., "Close": close, "High": 106., "Low": 94.,
                       "Volume": 100.}, index=pd.bdate_range("2024-01-01", periods=len(close)))
    df["High"] = df[["High", "Close"]].max(axis=1)
    df["Low"] = df[["Low", "Close"]].min(axis=1)
    return df


@pytest.mark.parametrize("prices,action", [
    ([105.5], "open_long"), ([94.5], "open_short"),
    ([107., 100.9], "close_long"), ([93., 99.1], "close_short"),
])
def test_four_intents_through_scanner(prices, action):
    df = bars(*prices)
    provider = Mock()
    provider.get_daily.return_value = df
    config = {"watchlist": [{"symbol": "QQQ", "active": "donchian_breakout"}],
              "strategy": {"donchian_breakout": {"volume_confirm": False}}}
    result = build_signals(config, df.index[-1].date(), provider)
    assert not result["items"] and not result["alerts_unavailable"]
    alert, = result["strategy_alerts"]
    assert alert["action"] == action and alert["primary"]
    assert alert["level"] == "alert"
    assert alert["paths"][0]["missing"]


@pytest.mark.parametrize("prices,action", [
    ([107., 100.4], "close_long"), ([93., 99.6], "close_short"),
])
def test_crossed_channel_midpoint_is_an_exit_not_a_preview(prices, action):
    strategy = DonchianBreakout(volume_confirm=False)
    frame = strategy.calculate_indicators(bars(*prices))
    state = replay_actions(strategy, frame).iloc[-1]
    assert state.action == action
    assert strategy_alerts(strategy, frame, state) == []


def test_breakout_requires_volume_and_never_repeats_an_action():
    strategy = DonchianBreakout(volume_confirm=True)
    for price, volume, expected in [(105.5, 90, 2), (107, 90, 1), (105.5, 200, 1), (107, 200, 0)]:
        df = bars(price)
        df.loc[df.index[-1], "Volume"] = volume
        frame = strategy.calculate_indicators(df)
        state = replay_actions(strategy, frame).iloc[-1]
        alerts = strategy_alerts(strategy, frame, state)
        if not expected:
            assert state.action == "open_long" and not alerts
        else:
            path = alerts[0]["paths"][0]
            assert len(path["missing"]) == expected
            assert len(path["met"]) == 2 - expected
            assert (path["level"] == "info") == (volume == 90)


def test_long_only_cross_uses_position_not_j_extremes():
    df = bars(100)
    df["K"], df["D"], df["J"] = 49.8, 50., 120.
    df["MACD"], df["MACD_signal"], df["ATR"] = 1.01, 1., .2
    flat = {"action": "hold", "position_after": 0}
    held = {"action": "hold", "position_after": 1, "entry_index": 50}
    weekly = WeeklyMACD_KDJ()
    alert, = strategy_alerts(weekly, df, flat)
    assert alert["action"] == "open_long" and "金叉" in alert["paths"][0]["missing"][0]
    df["K"] = 50.1
    assert not strategy_alerts(weekly, df, flat)
    exit_alert, = strategy_alerts(weekly, df, held)
    assert exit_alert["action"] == "close_long" and len(exit_alert["paths"]) == 1
    assert "死叉" in exit_alert["paths"][0]["missing"][0]
    assert len(strategy_alerts(DailyMACD_KDJ(), df, held)[0]["paths"]) == 2
    assert not strategy_alerts(weekly, df.iloc[:5], flat)
    df["MACD"] = float("nan")
    assert not strategy_alerts(weekly, df, held)


def test_spy_gate_is_an_explicit_missing_condition():
    df = bars(101, 100.9)
    strategy = SPYMABreakout(spy_df=bars(99, 98), ma_period=20, high_period=5)
    frame = strategy.calculate_indicators(df)
    alert, = strategy_alerts(strategy, frame, replay_actions(strategy, frame).iloc[-1])
    assert alert["level"] == "info"
    assert any("SPY" in msg for msg in alert["paths"][0]["missing"])


def test_turtle_cover_uses_entry_atr_and_low_not_close():
    strategy = TurtleTrading(long_period=30, channel_period=20, trail_atr_mult=2)
    frame = bars(100)
    frame["ATR"] = 10.
    frame.loc[frame.index[-3], "ATR"] = 3.25
    alert, = strategy_alerts(strategy, frame, {"action": "hold", "position_after": -1,
                                               "entry_index": len(frame) - 2})
    assert alert["action"] == "close_short"
    assert "100.50" in alert["paths"][0]["missing"][0]


@pytest.mark.parametrize("strategy,columns,expected", [
    (WeeklyMACD(), {"MACD": 0.99, "MACD_signal": 1.}, "金叉"),
    (ATRBreakout(), {"Upper_band": 101.}, "上穿"),
    (TrendFollower(), {"SMA_short": 101., "SMA_long": 100., "ADX": 100.,
                       "+DI": 19.5, "-DI": 20.}, "+DI"),
    (RSI2MeanReversion(ma_trend=20), {"RSI": 3., "MA200": 99.}, "连续三个"),
])
def test_entry_checklist_names_the_missing_gate(strategy, columns, expected):
    df = bars(100).assign(**columns)
    alert, = strategy_alerts(strategy, df, {"action": "hold", "position_after": 0})
    assert alert["action"] == "open_long"
    assert expected in alert["paths"][0]["missing"][0]


def test_spy_load_is_lazy_and_retries_after_failure(monkeypatch):
    fetch = Mock(side_effect=[RuntimeError("offline"), bars(101.)])
    monkeypatch.setattr("data.DataProvider.get_daily", fetch)
    strategy = SPYMABreakout(ma_period=20, high_period=5)
    fetch.assert_not_called()
    frame = strategy.calculate_indicators(bars(101.))
    assert not frame.Signal.any()
    alert, = strategy_alerts(strategy, frame, replay_actions(strategy, frame).iloc[-1])
    assert "暂停开仓" in alert["paths"][0]["missing"][0]
    assert strategy.calculate_indicators(bars(101.)).Signal.iloc[-1] == 1


@pytest.mark.parametrize("spy", [pd.DataFrame(), bars(101.), bars(101., 102.).tail(3)])
def test_spy_no_stale_or_insufficient_approval(spy):
    strategy = SPYMABreakout(spy_df=spy, ma_period=20, high_period=5)
    frame = strategy.calculate_indicators(bars(101., 102.))
    assert not frame.SPY_available.iloc[-1]
    assert frame.Signal.iloc[-1] == 0
    assert strategy.check_exit(frame, -1, 10., 102.)[0]


def test_spy_outage_is_shared_and_visible_during_scan():
    provider = Mock()
    def fetch(symbol, **kwargs):
        if symbol == "SPY":
            raise RuntimeError("offline")
        return bars(101.)
    provider.get_daily.side_effect = fetch
    config = {"watchlist": [{"symbol": s, "active": "spy_ma_breakout"} for s in ("KO", "QQQ")],
              "strategy": {"spy_ma_breakout": {"ma_period": 20, "high_period": 5}}}
    result = build_signals(config, bars(101.).index[-1].date(), provider)
    assert not result["items"]
    assert any("暂停开仓" in msg and "KO、QQQ" in msg for msg in result["errors"])
    assert sum(c.args[0] == "SPY" for c in provider.get_daily.call_args_list) == 1
