"""Dashboard tables with placeholder text must serialize without Arrow repair."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pyarrow as pa


def test_position_watch_mixed_holding_days_are_arrow_serializable(monkeypatch):
    import dashboard.signals as signals

    held = {
        "symbol": "HELD", "strategy": "weekly_macd", "status": "持有",
        "direction": "LONG", "action": "hold", "entry_date": "2026-11-15",
        "entry_price": 100.0, "current_price": 105.0, "pnl_pct": 5.0,
        "stop_price": 90.0, "distance_pct": 14.3, "days_held": 5,
    }
    closed = {
        **held, "symbol": "FLAT", "status": "卖出", "entry_date": None,
        "entry_price": None, "stop_price": None, "distance_pct": None,
        "days_held": None,
    }
    streamlit = MagicMock()
    monkeypatch.setattr(signals, "st", streamlit)
    monkeypatch.setattr(
        signals, "compute_hypothetical_positions", lambda *args, **kwargs: [held, closed],
    )
    monkeypatch.setattr(signals, "compute_symbol_sentiment", lambda df: None)

    signals.render_position_watch({}, pd.Timestamp("2026-11-20"), MagicMock())

    frame = streamlit.dataframe.call_args.args[0].data
    assert frame["持仓天"].tolist() == ["5", "—"]
    pa.Table.from_pandas(frame)


def test_single_backtest_mixed_recovery_days_are_arrow_serializable(monkeypatch):
    import dashboard.single_backtest as single

    episodes = [
        {
            "peak_date": pd.Timestamp("2026-01-01"),
            "trough_date": pd.Timestamp("2026-01-03"),
            "recovery_date": pd.Timestamp("2026-01-05") if recovered else pd.NaT,
            "depth_pct": -10.0,
            "duration_to_trough_days": 2 if recovered else float("nan"),
            "duration_to_recovery_days": 4 if recovered else float("nan"),
        }
        for recovered in (True, False)
    ]
    summary = {
        "avg_drawdown_pct": -10.0,
        "pct_time_underwater": 50.0,
        "recovery_stats": {"n_episodes": 0, "still_in_drawdown": False},
        "top_episodes": episodes,
    }
    metrics = {
        "sortino": 1.0, "calmar": 1.0, "omega": 1.0,
        "pain_index_pct": 1.0, "pain_ratio": 1.0,
    }
    streamlit = MagicMock()
    streamlit.columns.return_value = [MagicMock() for _ in range(5)]
    monkeypatch.setattr(single, "st", streamlit)
    monkeypatch.setattr(single, "risk_adjusted_summary", lambda rets: metrics)
    monkeypatch.setattr(single, "underwater_curve", lambda rets: pd.Series(dtype=float))
    monkeypatch.setattr(single, "drawdown_summary", lambda rets, top_n: summary)
    result = SimpleNamespace(
        equity_curve=pd.Series([100.0, 90.0], index=pd.date_range("2026-01-01", periods=2)),
    )

    single._render_risk_adjusted_section(result)

    frame = streamlit.dataframe.call_args.args[0]
    assert frame["至谷底天数"].tolist() == ["2", "-"]
    assert frame["回本天数"].tolist() == ["4", "-"]
    pa.Table.from_pandas(frame)


def test_kill_switch_history_mixed_counts_are_arrow_serializable(monkeypatch):
    import dashboard.kill_switch as panel

    cache = MagicMock()
    cache.load_alert_history.return_value = [
        {
            "ts": "2026-11-20T10:00:00", "alert_type": "kill_switch",
            "payload": {"orders": [{}], "errors": []},
        },
        {
            "ts": "2026-11-21T10:00:00", "alert_type": "kill_switch_reset",
            "payload": {},
        },
    ]
    streamlit = MagicMock()
    monkeypatch.setattr(panel, "st", streamlit)

    panel._render_recent_history(cache)

    frame = pd.DataFrame(streamlit.dataframe.call_args.args[0])
    assert frame["下单数"].tolist() == ["1", "—"]
    assert frame["错误数"].tolist() == ["0", "—"]
    pa.Table.from_pandas(frame)
