from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from api.services import decision_summary, research, risk_analytics, today
from data.cache import CacheManager
from .support import _Provider, _client


def test_market_state_contract_uses_historical_vix(monkeypatch):
    provider = _Provider()
    monkeypatch.setattr(today, "get_fear_greed", lambda **kw: (50, "neutral"))
    monkeypatch.setattr(today, "get_realtime_vix", lambda: (_ for _ in ()).throw(
        AssertionError("historical requests must not use realtime VIX")
    ))
    with _client(provider) as client:
        response = client.get("/api/v1/market-state?date=2024-02-23")
    assert response.status_code == 200
    body = response.json()
    assert body["target_date"] == "2024-02-23"
    assert body["vix_source"] == "eod"
    assert body["fear_greed"] is None
    assert [item["symbol"] for item in body["benchmarks"]] == ["SPY", "QQQ", "CN"]
    assert body["benchmarks"][0]["as_of"] == "2024-02-23"
    assert body["vix_eod_as_of"] == "2024-02-23"
    assert body["vix_spy_warning"] == "both_up"
    assert body["benchmarks"][2]["sentiment"]["score"] is not None
    assert body["trend"][-1]["date"] == "2024-02-23"
    assert len(body["trend"]) == 90


def test_market_state_cnn_reading_is_optional(monkeypatch):
    monkeypatch.setattr(today, "get_realtime_vix", lambda: 23.6)
    with _client(_Provider()) as client:
        monkeypatch.setattr(today, "get_fear_greed", lambda **kw: (0, "extreme fear"))
        body = client.get("/api/v1/market-state").json()
        assert body["fear_greed"] == {"score": 0, "rating": "extreme fear"}
        monkeypatch.setattr(today, "get_fear_greed", lambda **kw: None)
        fallback = client.get("/api/v1/market-state").json()
        assert fallback["fear_greed"] is None
        assert fallback["vix"] == body["vix"]


def test_market_state_degrades_when_source_is_missing():
    provider = _Provider()
    provider.frames["^VIX"] = pd.DataFrame()
    with _client(provider) as client:
        response = client.get("/api/v1/market-state?date=2024-02-23")
    assert response.status_code == 200
    assert response.json()["level"] == "yellow"
    assert response.json()["vix"] is None
    assert "^VIX 行情为空" in response.json()["errors"]


def test_signals_are_research_only_and_do_not_persist(monkeypatch):
    provider = _Provider()

    class FakeScanner:
        def __init__(self, provider_arg, cache, lookback_years, preview):
            assert provider_arg.source is provider
            assert preview is today.strategy_alerts
            assert cache is None
            assert lookback_years == 3

        def scan(self, config, target_date):
            return [{
                "symbol": "AAPL", "name": "Apple",
                "strategy": "weekly_macd_kdj", "signal": 1,
                "action": "open_long", "action_reason": "test",
                "price": 162.0, "atr": 3.5, "bar_date": target_date,
                "indicators": {"RSI": 55.2},
            }, {
                "symbol": "AAPL", "name": "Apple",
                "strategy": "spy_ma_breakout", "signal": 0,
                "action": "hold", "action_reason": "",
                "price": 162.0, "atr": 3.5, "bar_date": target_date,
                "strategy_alerts": [{"action": "close_long", "level": "warn",
                                     "paths": [{"level": "warn", "missing": ["止盈"], "met": []}]}],
                "indicators": {"K": 50.0, "D": 50.2},
            }]

    monkeypatch.setattr(today, "SignalScanner", FakeScanner)
    with _client(provider) as client:
        response = client.get("/api/v1/signals?date=2024-02-23")
    assert response.status_code == 200
    body = response.json()
    assert body["counts"]["open_long"] == 1
    assert body["missing_symbols"] == []
    assert body["items"][0]["primary"] is True
    assert body["items"][0]["sentiment"]["as_of"] == "2024-02-23"
    assert body["items"][0]["stop_price"] == 155.0
    assert body["items"][0]["target_price"] == 172.5
    assert body["items"][0]["other_strategies"][0]["strategy"] == "spy_ma_breakout"
    assert body["scan_count"] == 2
    assert body["proximity"][0]["symbol"] == "AAPL"
    assert body["strategy_alerts"][0]["action_label"] == "多头平仓"
    assert not body["strategy_alerts"][0]["primary"]
    assert body["strategy_alerts"][0]["paths"][0]["missing"] == ["止盈"]


def test_position_watch_is_explicitly_simulated(monkeypatch):
    provider = _Provider()
    monkeypatch.setattr(today, "compute_hypothetical_positions", lambda *args, **kwargs: [{
        "symbol": "AAPL", "strategy": "weekly_macd_kdj", "status": "持有",
        "direction": "LONG", "action": "hold", "entry_date": "2024-02-01",
        "entry_price": 155.0, "current_price": 162.0,
        "pnl_pct": 4.5, "stop_price": 159.0, "distance_pct": 1.9,
        "days_held": 22,
    }])
    with _client(provider) as client:
        response = client.get("/api/v1/position-watch?date=2024-02-23")
    assert response.status_code == 200
    body = response.json()
    assert body["open_count"] == 1
    assert body["near_stop_count"] == 1
    assert body["items"][0]["near_stop"] is True
    assert body["items"][0]["price_as_of"] == "2024-02-23"
    assert body["items"][0]["sentiment"]["as_of"] == "2024-02-23"


def test_context_and_date_validation():
    provider = _Provider()
    with _client(provider) as client:
        context = client.get("/api/v1/context")
        invalid = client.get("/api/v1/signals?date=not-a-date")
    assert context.status_code == 200
    assert context.json()["watchlist"][0]["symbol"] == "AAPL"
    assert invalid.status_code == 422


def test_decision_summary_keeps_gate_analysis_read_only(tmp_path, monkeypatch):
    provider = _Provider()
    cache = CacheManager(db_path=str(tmp_path / "summary.db"))
    monkeypatch.setattr(cache, "save_risk_snapshot", lambda *args: pytest.fail("GET wrote risk snapshot"))
    monkeypatch.setattr(decision_summary, "load_risk_portfolio", lambda *args, **kwargs: (
        pd.DataFrame({
            "AAPL": provider.frames["AAPL"]["Close"],
            "QQQ": provider.frames["QQQ"]["Close"],
        }), {"AAPL": 1.0, "QQQ": 1.0}, {},
    ))

    class FakeScanner:
        def __init__(self, provider_arg, cache, lookback_years, preview):
            assert cache is None

        def scan(self, config, target_date):
            return [{
                "symbol": "AAPL", "name": "Apple", "strategy": "weekly_macd_kdj",
                "signal": -1, "action": "open_short", "action_reason": "research",
                "price": 160.0, "atr": 3.0, "bar_date": target_date, "indicators": {},
            }]

    monkeypatch.setattr(today, "SignalScanner", FakeScanner)
    with _client(provider, cache=cache) as client:
        response = client.get("/api/v1/decision-summary?date=2024-02-23")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["signals_total"] == 1
    assert body["rejected"][0]["reason"] == "SHORT_ENTRY_RESEARCH_ONLY"
    assert body["risk_snapshot"] is not None
    assert body["risk_delta"] is None
    assert cache.load_risk_snapshot("2024-02-23") is None
    cache.close()


def test_decision_summary_operational_state_prefers_matching_snapshot(tmp_path):
    cache = CacheManager(db_path=str(tmp_path / "operational-state.db"))
    target = date(2024, 2, 23)
    cache.save_risk_state("trading_paused", "True")
    cache.save_risk_state("pause_reason", "legacy")
    cache.save_risk_state("risk_operational_snapshot", "not-json")
    assert decision_summary._operational_state(cache, target) == (None, False, "")
    cache.save_risk_state("date", target.isoformat())
    assert decision_summary._operational_state(cache, target) == (None, True, "legacy")
    cache.save_risk_state("date", "2024-02-22")
    cache.save_risk_state("risk_operational_snapshot", '{"as_of":"2024-02-22","paused":false}')
    assert decision_summary._operational_state(cache, target) == (None, False, "")
    cache.save_risk_state(
        "risk_operational_snapshot",
        '{"as_of":"2024-02-23","paused":false,"pause_reason":""}',
    )
    snapshot, paused, reason = decision_summary._operational_state(cache, target)
    assert snapshot["as_of"] == "2024-02-23"
    assert paused is False and reason == ""
    cache.save_risk_state("kill_switch:state", '{"active":true,"reason":"manual"}')
    assert decision_summary._operational_state(cache, date.today())[1:] == (True, "Kill Switch: manual")
    assert decision_summary._operational_state(cache, target)[1:] == (False, "")
    cache.close()


def test_decision_summary_gate_checks_long_short_and_exit():
    config = {"market_state": {"enabled": True}}
    market = {"regime": "RANGING", "volatility": "NORMAL"}
    signals = [
        {"symbol": "AAPL", "strategy": "weekly_macd_kdj", "action": "open_long"},
        {"symbol": "QQQ", "strategy": "weekly_macd_kdj", "action": "open_short"},
        {"symbol": "AAPL", "strategy": "weekly_macd_kdj", "action": "close_long"},
    ]
    rejected = decision_summary._rejected(config, market, signals)
    assert {row["reason"] for row in rejected} == {
        "RANGING_BLOCK_WEEKLY_MACD_KDJ", "SHORT_ENTRY_RESEARCH_ONLY",
    }
    assert decision_summary._gate_state({"regime": None, "volatility": None}) is None
    assert decision_summary._rejected({}, {"regime": None, "volatility": None},
                                      signals[:1]) == []


def test_decision_summary_risk_delta_uses_previous_snapshot_without_saving(monkeypatch):
    provider = _Provider()
    prices = pd.DataFrame({
        "AAPL": provider.frames["AAPL"]["Close"],
        "QQQ": provider.frames["QQQ"]["Close"],
    })
    weights = {"AAPL": 1.0, "QQQ": 1.0}
    monkeypatch.setattr(decision_summary, "load_risk_portfolio", lambda *args, **kwargs: (
        prices, weights, {},
    ))
    previous = {"var_pct": 1.0, "hhi": 5000.0, "sector_hhi": 5000.0, "effective_n": 2.0}
    cache = SimpleNamespace(load_previous_risk_snapshot=lambda as_of: ("2024-02-22", previous))
    snapshot, delta = decision_summary._risk_snapshot({}, date(2024, 2, 23), provider, cache)
    assert delta["comparison_date"] == "2024-02-22"
    assert delta["hhi"] == pytest.approx(snapshot["hhi"] - previous["hhi"])
    monkeypatch.setattr(decision_summary, "load_risk_portfolio", lambda *args, **kwargs: (
        prices[["AAPL"]], {"AAPL": 1.0}, {},
    ))
    with pytest.raises(risk_analytics.RiskDataUnavailable):
        decision_summary._risk_snapshot({}, date(2024, 2, 23), provider, cache)


@pytest.mark.parametrize("level,top,paused,signals,rejected,expected", [
    ("yellow", "normal", True, [1], [], "paused"),
    ("red", "normal", False, [1], [], "red"),
    ("yellow", "normal", False, [], [], "no_signal"),
    ("yellow", "normal", False, [1], [1], "all_blocked"),
    ("yellow", "high", False, [1, 2], [1], "top_caution"),
    ("yellow", "normal", False, [1, 2], [1], "actionable"),
])
def test_decision_summary_verdicts(level, top, paused, signals, rejected, expected):
    code, text = decision_summary._verdict(
        {"level": level, "top_risk_level": top}, paused, "manual", signals, rejected,
    )
    assert code == expected
    assert text


def test_decision_summary_degrades_independent_sections(monkeypatch):
    market = {
        "level": "yellow", "reasons": [], "top_risk_level": "normal",
        "top_risk_reasons": [], "sentiment": {"label": "neutral"},
        "regime": None, "volatility": None, "errors": ["market missing"],
    }
    monkeypatch.setattr(decision_summary, "build_market_state", lambda *args: market)
    monkeypatch.setattr(decision_summary, "build_signals", lambda *args: {
        "items": [], "errors": ["scan missing"],
    })
    monkeypatch.setattr(decision_summary, "_rejected", lambda *args: 1 / 0)
    monkeypatch.setattr(decision_summary, "_risk_snapshot", lambda *args: 1 / 0)
    monkeypatch.setattr(decision_summary, "_operational_state", lambda *args: (None, False, ""))
    result = decision_summary.build_decision_summary({}, date(2024, 2, 23), None, None)
    assert result["verdict_code"] == "no_signal"
    assert result["risk_snapshot"] is None
    assert result["errors"] == [
        "market missing", "scan missing", "信号门禁分析不可用", "风险快照不可用",
    ]


def test_market_state_dates_the_vix_close_actually_used():
    provider = _Provider()
    provider.frames["SPY"] = provider.frames["SPY"].loc[:"2024-02-21"]
    provider.frames["^VIX"].loc["2024-02-22":, "Close"] = 49.
    with _client(provider) as client:
        response = client.get("/api/v1/market-state?date=2024-02-23")
    assert response.status_code == 200
    body = response.json()
    assert body["vix_eod_as_of"] == "2024-02-21"
    assert body["vix"] == round(provider.frames["^VIX"].loc["2024-02-21", "Close"], 2)

@pytest.mark.parametrize("spy,vix,expected", [
    (101, 18, "both_up"), (99, 14, "both_down"), (99, 18, None),
    (100, 18, None), (101, float("nan"), None), (101, 0, None),
])
def test_warning_uses_only_matching_consecutive_sessions(spy, vix, expected):
    days = pd.to_datetime(["2024-02-16", "2024-02-20"])  # NYSE holiday weekend
    prices = pd.DataFrame({"Close": [100, spy]}, index=days)
    volatility = pd.DataFrame({"Close": [16, vix]}, index=days)
    assert today._vix_spy_warning(prices, volatility) == expected
    assert today._vix_spy_warning(prices, volatility.iloc[:1]) is None
    volatility.index = pd.to_datetime(["2024-02-15", "2024-02-20"])
    assert today._vix_spy_warning(prices, volatility) is None
    prices.index = volatility.index
    assert today._vix_spy_warning(prices, volatility) is None


def test_warning_excludes_session_before_close(monkeypatch):
    days = pd.to_datetime(["2024-02-22", "2024-02-23"])
    values = pd.DataFrame({"Close": [10, 11]}, index=days)
    calendar = SimpleNamespace(previous_session=lambda day: days[0],
                               session_close=lambda day: pd.Timestamp.now(tz="UTC") + pd.Timedelta(hours=1))
    monkeypatch.setattr(today.xcals, "get_calendar", lambda key: calendar)
    assert today._vix_spy_warning(values, values) is None
