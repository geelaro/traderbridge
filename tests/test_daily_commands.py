"""Offline checks for the independent scan, closing brief and optimization commands."""

from datetime import date, datetime, timezone
from unittest.mock import Mock

import pytest

from scripts import daily_report, daily_scan, optimize
from utils.env import load_toml
from utils.notify import Notifier


def test_history_cli_does_not_scan_or_require_config(monkeypatch):
    history = Mock()
    monkeypatch.setattr(daily_scan, "show_history", history)
    daily_scan.main(["--history", "--config", "missing.toml", "--date", "2026-01-08"])
    history.assert_called_once_with(end=date(2026, 1, 8))


def test_last_closed_session_handles_holiday_and_early_close():
    # Friday following Thanksgiving: 13:00 New York close.
    assert daily_report.latest_close(datetime(2025, 11, 28, 17, 59, tzinfo=timezone.utc)) == date(2025, 11, 26)
    assert daily_report.latest_close(datetime(2025, 11, 28, 18, 1, tzinfo=timezone.utc)) == date(2025, 11, 28)


def test_brief_no_actions_keeps_positions_and_flags_missing_data(monkeypatch):
    monkeypatch.setattr(daily_report, "build_market_state", Mock(return_value={
        "benchmarks": [], "level": "yellow", "vix": None, "vix_eod_as_of": None,
        "vix_source": "eod", "sentiment": {"label": "未知"},
    }))
    monkeypatch.setattr(daily_report, "build_signals", Mock(return_value={
        "items": [], "scan_count": 2, "missing_symbols": ["KO"], "strategy_alerts": [],
    }))
    monkeypatch.setattr(daily_report, "summarize_scan", Mock(return_value={
        "risk_snapshot": None, "errors": [], "trading_paused": False,
        "verdict_text": "今日无策略动作", "rejected": [],
    }))
    monkeypatch.setattr(daily_report, "build_positions", Mock(return_value={
        "items": [{"symbol": "TEST", "status": "持有", "pnl_pct": -5, "distance_pct": -1,
                   "near_stop": True}], "errors": [],
    }))
    sections = dict(daily_report.build_brief({}, date(2026, 12, 14), None, None))
    assert "未检测到动作" in sections["策略动作"]
    assert "KO" in sections["数据提示"]
    assert "TEST" in sections["策略持仓 · 非实盘"]
    assert not any("决策卡" in title or "复盘卡" in title for title in sections)
    assert "越过" in sections["下一交易日关注"]


def test_report_preview_and_explicit_delivery(monkeypatch):
    monkeypatch.setattr(daily_report, "DataProvider", Mock())
    monkeypatch.setattr(daily_report, "CacheManager", Mock())
    monkeypatch.setattr(daily_report, "build_brief", Mock(return_value=[("策略动作", "无动作")]))
    send = Mock(return_value=True)
    monkeypatch.setattr(Notifier, "_send", send)
    args = ["--date", "2025-11-28"]
    daily_report.main(args)
    send.assert_not_called()
    daily_report.main(args + ["--notify"])
    card = send.call_args.args[0]["card"]
    assert "2025-11-28" in card["header"]["title"]["content"]
    assert "无动作" in card["elements"][0]["text"]["content"]
    send.return_value = False
    with pytest.raises(SystemExit, match="日报发送失败"):
        daily_report.main(args + ["--notify"])


def test_optimize_is_preview_by_default_and_keeps_other_fields(tmp_path, monkeypatch):
    config = tmp_path / "watch.toml"
    original = '# keep\n[[watchlist]]\nsymbol="KO"\nactive="weekly_macd"\n[risk]\nlimit=2\n'
    config.write_text(original)
    run = Mock(return_value={"windows": [
        {"test_sharpe": 2}, {"test_sharpe": .1, "best_params": {"fast": 12}},
    ]})
    monkeypatch.setattr(optimize, "walk_forward", run)
    args = ["--date", "2025-01-01", "--config", str(config)]
    optimize.main(args)
    assert config.read_text() == original
    assert run.call_args.kwargs["end"] == "2025-01-01"
    optimize.main(args + ["--apply"])
    assert load_toml(config)["strategy"]["weekly_macd"]["fast"] == 12
    assert "# keep" in config.read_text() and load_toml(config)["risk"]["limit"] == 2
