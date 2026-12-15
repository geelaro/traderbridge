"""HTTP contract and read-only boundaries for the new local dashboard API."""

import ast
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api.main import app, get_cache, get_config, get_provider
from api.services import (
    decision_summary, performance, research, research_extra, research_factor,
    research_views, risk_analytics, today,
)
from analysis.risk_report import Section
from data.cache import CacheManager


@pytest.fixture(autouse=True)
def _clear_api_overrides():
    yield
    app.dependency_overrides.clear()


class _Provider:
    def __init__(self):
        dates = pd.bdate_range("2023-01-02", periods=300)
        self.frames = {}
        for symbol, base in (
            ("SPY", 400), ("QQQ", 300), ("^VIX", 20),
            ("510300", 4), ("510500", 6), ("AAPL", 150),
        ):
            close = base + np.linspace(0, base * 0.08, len(dates))
            self.frames[symbol] = pd.DataFrame({
                "Open": close,
                "High": close * 1.01,
                "Low": close * 0.99,
                "Close": close,
                "Volume": 1_000_000,
            }, index=dates)
        self.calls = []

    def get_daily(self, symbol, start, end):
        self.calls.append((symbol, start, end))
        frame = self.frames.get(symbol, pd.DataFrame())
        return frame.loc[start:end] if not frame.empty else frame


def _config():
    return {
        "scanner": {"lookback_years": 3},
        "watchlist": [{
            "symbol": "AAPL", "name": "Apple", "active": "weekly_macd_kdj",
        }],
    }


def _client(provider, config=_config, cache=None):
    app.dependency_overrides[get_config] = config
    app.dependency_overrides[get_provider] = lambda: provider
    if cache is not None:
        app.dependency_overrides[get_cache] = lambda: cache
    return TestClient(app)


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
            assert provider_arg is provider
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


def test_only_explicit_non_trading_writes():
    from fastapi.routing import iter_route_contexts

    assert {(route.path, method) for route in iter_route_contexts(app.routes)
            if (route.path or "").startswith("/api/v1/")
            for method in route.original_route.methods - {"GET", "HEAD"}} == {
        ("/api/v1/config/watchlist", "POST"),
        ("/api/v1/risk-report/send", "POST"),
        ("/api/v1/decision-summary/snapshot", "POST"),
    }


def test_single_backtest_returns_research_data_and_strict_json():
    provider = _Provider()
    with _client(provider) as client:
        response = client.get(
            "/api/v1/backtest/single",
            params={"symbol": "aapl", "strategy": "turtle_trading", "years": 1,
                    "date": "2024-02-23"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["symbol"] == "AAPL"
    assert body["data_as_of"] == "2024-02-23"
    assert body["bars"] > 200
    assert body["equity"][-1]["date"] == "2024-02-23"
    assert body["buy_hold"][0]["date"] == body["start"]
    assert body["metrics"]["initial_capital"] == 10000
    assert body["risk_adjusted"]["n_obs"] > 0
    assert "NaN" not in response.text and "Infinity" not in response.text


def test_backtest_input_and_data_validation():
    provider = _Provider()
    provider.frames["AAPL"] = pd.DataFrame()
    with _client(provider) as client:
        invalid_strategy = client.get(
            "/api/v1/backtest/single?symbol=AAPL&strategy=does_not_exist"
        )
        invalid_years = client.get("/api/v1/backtest/single?symbol=AAPL&years=11")
        no_data = client.get("/api/v1/backtest/single?symbol=AAPL")
        no_watchlist = client.get(
            "/api/v1/backtest/portfolio?strategy=does_not_exist"
        )
    assert invalid_strategy.status_code == 422
    assert invalid_years.status_code == 422
    assert no_data.status_code == 422
    assert no_watchlist.status_code == 422


def test_portfolio_backtest_uses_injected_provider(monkeypatch):
    provider = _Provider()
    monkeypatch.setattr(
        "engine.portfolio.DataProvider",
        lambda: (_ for _ in ()).throw(AssertionError("unexpected provider")),
    )
    with _client(provider) as client:
        response = client.get(
            "/api/v1/backtest/portfolio",
            params={"strategy": "turtle_trading", "allocation": "equal",
                    "years": 1, "date": "2024-02-23"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["symbols"] == ["AAPL"]
    assert body["metrics"]["initial_capital"] == 100000
    assert body["equity"][-1]["date"] == "2024-02-23"
    assert body["rejection_count"] >= 0
    assert "by_symbol" in body["pnl_attribution"]
    assert "longest_drawdown_bars" in body["portfolio_risk"]
    assert isinstance(body["drawdown_attribution"], list)
    assert provider.calls == [("AAPL", "2023-02-23", "2024-02-23")]
    assert "NaN" not in response.text and "Infinity" not in response.text


def test_portfolio_backtest_excludes_future_partial_week():
    provider = _Provider()
    with _client(provider) as client:
        response = client.get("/api/v1/backtest/portfolio?date=2024-02-19&years=1")
    assert response.status_code == 200
    body = response.json()
    assert body["data_as_of"] <= "2024-02-19"
    assert all(point["date"] <= "2024-02-19" for point in body["equity"])
    assert all(trade["entry_date"] <= "2024-02-19" for trade in body["trades"])
    assert "NaN" not in response.text and "Infinity" not in response.text


def test_pnl_is_historical_and_hypothetical_per_share(monkeypatch):
    provider = _Provider()

    class FakeCache:
        def query_trade_pnl(self, limit=10000):
            return [
                {"symbol": "AAPL", "side": "SELL", "qty": 1,
                 "entry_price": 100, "exit_price": 110, "pnl": 10,
                 "pnl_pct": 10, "exit_date": "2024-02-22", "order_id": "past"},
                {"symbol": "AAPL", "side": "SELL", "qty": 1,
                 "entry_price": 100, "exit_price": 120, "pnl": 20,
                 "pnl_pct": 20, "exit_date": "2024-03-01", "order_id": "future"},
            ]

    monkeypatch.setattr(performance, "compute_hypothetical_positions", lambda *args: [
        {"symbol": "AAPL", "entry_price": 100, "current_price": 105,
         "shares": 999, "direction": "LONG", "entry_date": "2024-02-01"},
    ])
    app.dependency_overrides[get_cache] = FakeCache
    with _client(provider) as client:
        response = client.get("/api/v1/pnl?period=all&date=2024-02-23")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["realized"]["total"] == 10
    assert body["realized"]["n_trades"] == 1
    assert body["unrealized"]["total"] == 5
    assert body["unrealized"]["by_symbol"][0]["shares"] == 1
    assert body["unrealized_basis"] == "hypothetical_per_share"
    assert body["mixed_total"] == 15


def test_risk_report_builds_once_and_serializes_nonfinite(monkeypatch):
    provider = _Provider()
    calls = []

    class FakeReport(performance.RiskReport):
        def __init__(self, config, provider_arg, cache):
            assert provider_arg is provider

        def build(self):
            calls.append(1)
            return {"as_of": "2024-02-23", "watchlist_size": 1,
                    "sections": [Section("Risk", metrics={"value": float("inf")})]}

    monkeypatch.setattr(performance, "RiskReport", FakeReport)
    app.dependency_overrides[get_cache] = lambda: object()
    with _client(provider) as client:
        response = client.get("/api/v1/risk-report")
    assert response.status_code == 200, response.text
    assert calls == [1]
    assert response.json()["sections"][0]["metrics"]["value"] is None


def test_real_risk_report_degrades_with_missing_market_data():
    provider = _Provider()
    app.dependency_overrides[get_cache] = lambda: object()
    with _client(provider) as client:
        response = client.get("/api/v1/risk-report")
    assert response.status_code == 200, response.text
    assert response.json()["watchlist_size"] == 1
    assert len(response.json()["sections"]) == 9


def test_api_does_not_import_ui_or_trading_layers():
    api_dir = Path(__file__).resolve().parents[1] / "api"
    for path in api_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(
                    ("live", "broker")
                ), path
            elif isinstance(node, ast.Import):
                assert all(not alias.name.startswith(
                    ("live", "broker")
                ) for alias in node.names), path
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr != "submit_order", path


def test_forward_returns_short_direction_and_unavailable_horizon(monkeypatch):
    provider = _Provider()

    class FakeStrategy:
        min_bars = 5

        def calculate_indicators(self, frame):
            frame["Signal"] = 0
            frame.iloc[10, frame.columns.get_loc("Signal")] = -1
            frame.iloc[-2, frame.columns.get_loc("Signal")] = -1
            return frame

    monkeypatch.setitem(research_views.STRATEGY_MAP, "api_test_signal", FakeStrategy)
    with _client(provider) as client:
        response = client.get(
            "/api/v1/research/forward-returns",
            params=[("symbol", "aapl"), ("strategy", "api_test_signal"),
                    ("direction", -1), ("horizon", 2), ("horizon", 10),
                    ("years", 1), ("date", "2024-02-23")],
        )
        no_long = client.get(
            "/api/v1/research/forward-returns?symbol=AAPL&strategy=api_test_signal"
            "&direction=1&date=2024-02-23"
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["direction"] == "short"
    assert body["n_signals"] == 2
    assert body["horizons"][0]["n"] == 1
    assert body["horizons"][0]["std"] is None
    assert body["samples"][0]["returns"]["2"] < 0
    assert body["samples"][1]["returns"] == {"2": None, "10": None}
    assert "NaN" not in response.text
    assert no_long.status_code == 200
    assert no_long.json()["n_signals"] == 0
    assert no_long.json()["samples"] == []


def test_forward_returns_weekly_uses_daily_horizons(monkeypatch):
    class Weekly:
        min_bars = 5

        def calculate_indicators(self, frame):
            weekly = frame.resample("W-FRI").last()
            weekly["Signal"] = 1
            return weekly

    monkeypatch.setitem(research_views.STRATEGY_MAP, "api_weekly", Weekly)
    with _client(_Provider()) as client:
        result = client.get("/api/v1/research/forward-returns?symbol=AAPL"
                            "&strategy=api_weekly&date=2024-02-19&years=1&horizon=1")
    assert result.status_code == 200
    samples = result.json()["samples"]
    assert samples[-1]["date"] == "2024-02-16"
    assert samples[-1]["returns"]["1"] is not None


def test_forward_returns_rejects_unbounded_inputs():
    provider = _Provider()
    provider.frames["AAPL"] = pd.DataFrame()
    with _client(provider) as client:
        too_long = client.get(
            "/api/v1/research/forward-returns?symbol=AAPL&horizon=505"
        )
        too_many = client.get(
            "/api/v1/research/forward-returns?symbol=AAPL&"
            + "&".join(f"horizon={n}" for n in range(1, 8))
        )
        no_data = client.get("/api/v1/research/forward-returns?symbol=AAPL")
    assert too_long.status_code == 422
    assert too_many.status_code == 422
    assert no_data.status_code == 422


def test_brinson_decomposition_and_short_exclusion(monkeypatch):
    provider = _Provider()
    etf = provider.frames["AAPL"].copy()
    etf["Close"] = 100.0
    provider.frames["XLK"] = etf
    monkeypatch.setattr(research_views, "compute_hypothetical_positions", lambda *args: [
        {"symbol": "AAPL", "direction": "LONG"},
        {"symbol": "QQQ", "direction": "SHORT"},
    ])
    with _client(provider) as client:
        response = client.get(
            "/api/v1/research/brinson?source=hypothetical&period=90d&date=2024-02-23"
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "hypothetical"
    assert body["symbols"] == ["AAPL"]
    assert body["excluded_short_symbols"] == ["QQQ"]
    assert body["symbol_data_as_of"]["AAPL"] == "2024-02-23"
    assert body["benchmark_data_as_of"]["XLK"] == "2024-02-23"
    assert "XLF" in body["missing_benchmark_etfs"]
    assert len(body["by_sector"]) == 1
    totals = body["totals"]
    assert totals["active_return"] == pytest.approx(
        totals["allocation"] + totals["selection"] + totals["interaction"]
    )


def test_brinson_falls_back_only_when_no_hypothetical_positions(monkeypatch):
    provider = _Provider()
    provider.frames["XLK"] = provider.frames["AAPL"].copy()
    monkeypatch.setattr(research_views, "compute_hypothetical_positions", lambda *args: [])
    with _client(provider) as client:
        fallback = client.get("/api/v1/research/brinson?date=2024-02-23")
    assert fallback.status_code == 200, fallback.text
    assert fallback.json()["fallback_to_watchlist"] is True
    assert fallback.json()["source"] == "watchlist"

    monkeypatch.setattr(research_views, "compute_hypothetical_positions", lambda *args: [
        {"symbol": "AAPL", "direction": "SHORT"},
    ])
    with _client(provider) as client:
        short_only = client.get("/api/v1/research/brinson?date=2024-02-23")
    assert short_only.status_code == 422


def test_brinson_requires_benchmark_data():
    provider = _Provider()
    with _client(provider) as client:
        response = client.get(
            "/api/v1/research/brinson?source=watchlist&date=2024-02-23"
        )
    assert response.status_code == 422


def _factor_inputs():
    dates = pd.bdate_range("2023-01-02", periods=300)
    rng = np.random.default_rng(17)
    factors = pd.DataFrame({
        "mkt": rng.normal(0.0003, 0.01, len(dates)),
        "smb": rng.normal(0.0001, 0.008, len(dates)),
        "hml": rng.normal(0.0001, 0.007, len(dates)),
        "rf": np.full(len(dates), 0.0001),
    }, index=dates)
    returns = 0.0002 + 0.7 * factors["mkt"] + 0.2 * factors["smb"]
    equity = 100000 * (1 + returns).cumprod()
    portfolio = SimpleNamespace(
        equity_curve=equity, total_return_pct=3.5,
        max_drawdown_pct=-5.0, total_trades=4,
    )
    return portfolio, factors


def test_factor_attribution_contract_with_rolling_alpha(monkeypatch):
    provider = _Provider()
    portfolio, factors = _factor_inputs()

    def fake_run(*args):
        assert args[-1] is provider
        return portfolio, ["AAPL"], "2023-02-23", "2024-02-23"

    class FakeFactorReturns:
        def __init__(self, mode, provider):
            assert mode == "ff3"
            assert provider is not None

        def load(self, start, end):
            return factors.loc[start:end]

    monkeypatch.setattr(research_factor, "run_portfolio_backtest", fake_run)
    monkeypatch.setattr(research_factor, "FactorReturns", FakeFactorReturns)
    portfolio.equity_curve = portfolio.equity_curve.loc["2023-02-23":"2024-02-23"]
    with _client(provider) as client:
        response = client.get(
            "/api/v1/research/factor-attribution?strategy=turtle_trading"
            "&allocation=equal&mode=ff3&years=1&rolling_window=252&date=2024-02-23"
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["symbols"] == ["AAPL"]
    assert body["portfolio_data_as_of"] == "2024-02-23"
    assert body["factor_data_as_of"] == "2024-02-23"
    assert body["regression"]["n_obs"] >= 250
    assert [item["name"] for item in body["regression"]["factors"]] == [
        "MKT", "SMB", "HML",
    ]
    assert body["annual_contribution"]
    assert body["rolling"]
    assert body["rolling_warning"] is None
    assert "NaN" not in response.text and "Infinity" not in response.text


def test_factor_attribution_degrades_for_short_rolling_history(monkeypatch):
    provider = _Provider()
    portfolio, factors = _factor_inputs()
    portfolio.equity_curve = portfolio.equity_curve.iloc[-80:]
    monkeypatch.setattr(research_factor, "run_portfolio_backtest", lambda *args: (
        portfolio, ["AAPL"], "2023-02-23", "2024-02-23",
    ))
    monkeypatch.setattr(research_factor, "FactorReturns", lambda **kwargs: SimpleNamespace(
        load=lambda start, end: factors.loc[start:end],
    ))
    with _client(provider) as client:
        response = client.get(
            "/api/v1/research/factor-attribution?mode=ff3&rolling_window=252"
            "&date=2024-02-23"
        )
    assert response.status_code == 200, response.text
    assert response.json()["regression"]["n_obs"] >= 30
    assert response.json()["rolling"] == []
    assert "need >=" in response.json()["rolling_warning"]


def test_factor_attribution_rejects_incomplete_factor_data(monkeypatch):
    provider = _Provider()
    portfolio, factors = _factor_inputs()
    monkeypatch.setattr(research_factor, "run_portfolio_backtest", lambda *args: (
        portfolio, ["AAPL"], "2023-02-23", "2024-02-23",
    ))
    monkeypatch.setattr(research_factor, "FactorReturns", lambda **kwargs: SimpleNamespace(
        load=lambda start, end: factors.drop(columns="hml"),
    ))
    with _client(provider) as client:
        missing = client.get("/api/v1/research/factor-attribution?mode=ff3")
        invalid_mode = client.get("/api/v1/research/factor-attribution?mode=ff5")
        invalid_window = client.get(
            "/api/v1/research/factor-attribution?rolling_window=751"
        )
    assert missing.status_code == 422
    assert "hml" in missing.json()["detail"]
    assert invalid_mode.status_code == 422
    assert invalid_window.status_code == 422


def test_factor_attribution_uses_same_provider_for_backtest_and_etfs():
    provider = _Provider()
    dates = provider.frames["AAPL"].index
    for seed, symbol in enumerate(("SPY", "IWM", "IVE", "IVW", "SHV"), start=1):
        rng = np.random.default_rng(seed)
        close = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.01, len(dates))))
        provider.frames[symbol] = pd.DataFrame({
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Volume": 1_000_000,
        }, index=dates)
    with _client(provider) as client:
        response = client.get(
            "/api/v1/research/factor-attribution?strategy=turtle_trading"
            "&allocation=equal&mode=ff3&years=1&rolling_window=252&date=2024-02-23"
        )
    assert response.status_code == 200, response.text
    assert response.json()["regression"]["n_obs"] >= 30
    assert {symbol for symbol, _, _ in provider.calls} >= {
        "AAPL", "SPY", "IWM", "IVE", "IVW", "SHV",
    }
    assert "NaN" not in response.text and "Infinity" not in response.text


def test_risk_analytics_returns_partial_sections_with_data_dates():
    provider = _Provider()
    with _client(provider) as client:
        response = client.get(
            "/api/v1/risk/analytics?source=watchlist&years=1&date=2024-02-23"
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested_symbols"] == ["AAPL"]
    assert body["used_symbols"] == ["AAPL"]
    assert body["symbol_data_as_of"]["AAPL"] == "2024-02-23"
    assert body["concentration"]["n_holdings"] == 1
    assert body["n_return_bars"] > 200
    assert body["var"] is not None
    assert body["coverage"] is None
    assert body["stress"] is not None
    assert "NaN" not in response.text and "Infinity" not in response.text


def test_risk_coverage_serializes_daily_series():
    provider = _Provider()
    dates = pd.bdate_range(end="2024-02-23", periods=540)
    prices = 100 + np.sin(np.arange(len(dates)) / 5)
    provider.frames["AAPL"] = pd.DataFrame({"Close": prices}, index=dates)
    with _client(provider) as client:
        response = client.get("/api/v1/risk/analytics?source=watchlist&years=3&date=2024-02-23")
    assert response.status_code == 200
    for result in response.json()["coverage"].values():
        assert len(result["var_series"]) == result["n_oos"] > 0
        assert result["var_series"].keys() == result["violation_series"].keys()
        assert sum(result["violation_series"].values()) == result["n_violations"]
        assert max(result["var_series"]) == "2024-02-23"


def test_risk_what_if_is_read_only_and_reconciles_weights():
    provider = _Provider()
    with _client(provider) as client:
        response = client.get(
            "/api/v1/risk/what-if?source=watchlist&preset=current"
            "&years=1&date=2024-02-23"
        )
        bad_confidence = client.get(
            "/api/v1/risk/analytics?coverage_confidence=0.9"
        )
        bad_preset = client.get("/api/v1/risk/what-if?preset=submit_order")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["before_weights"] == body["after_weights"] == {"AAPL": 1.0}
    assert body["comparison"]["deltas"]["hhi"] == pytest.approx(0)
    assert bad_confidence.status_code == 422
    assert bad_preset.status_code == 422


def test_risk_analytics_excludes_short_and_missing_prices(monkeypatch):
    provider = _Provider()
    config = {"watchlist": [
        {"symbol": "AAPL", "active": "turtle_trading"},
        {"symbol": "MISSING", "active": "turtle_trading"},
    ]}
    monkeypatch.setattr(risk_analytics, "compute_hypothetical_positions", lambda *args: [
        {"symbol": "AAPL", "direction": "LONG"},
        {"symbol": "MISSING", "direction": "LONG"},
        {"symbol": "QQQ", "direction": "SHORT"},
    ])
    with _client(provider, lambda: config) as client:
        response = client.get(
            "/api/v1/risk/analytics?source=hypothetical&years=1&date=2024-02-23"
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested_symbols"] == ["AAPL", "MISSING"]
    assert body["used_symbols"] == ["AAPL"]
    assert body["missing_symbols"] == ["MISSING"]
    assert body["excluded_short_symbols"] == ["QQQ"]


def test_historical_analog_excludes_target_bar_from_history():
    provider = _Provider()
    frame = provider.frames["AAPL"].copy()
    for index in (50, 100, len(frame) - 1):
        frame.iloc[index, frame.columns.get_loc("Close")] *= 0.94
    provider.frames["AAPL"] = frame
    with _client(provider) as client:
        response = client.get(
            "/api/v1/research/historical-analog?symbol=AAPL&years=5"
            "&threshold_pct=-3&top_n=5&date=2024-02-23"
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["threshold_met"] is True
    assert body["historical_event_count"] == 2
    assert all(item["date"] != body["data_as_of"] for item in body["closest"])
    assert "NaN" not in response.text


def test_monte_carlo_is_deterministic_and_does_not_write(monkeypatch):
    provider = _Provider()
    dates = pd.bdate_range("2023-01-02", periods=100)
    closed = [SimpleNamespace(pnl=pnl) for pnl in (20, -10, 15, -5, 8, -12)]

    class FakePortfolio:
        def __init__(self, legs, initial_capital):
            assert initial_capital == 10000
            assert [leg.symbol for leg in legs] == ["AAPL"]

        def run(self, start, end, provider):
            return SimpleNamespace(
                initial_capital=10000,
                closed_trades=closed,
                equity_curve=pd.Series(10000, index=dates),
            )

    monkeypatch.setattr(research_extra, "PortfolioBacktest", FakePortfolio)
    with _client(provider) as client:
        params = ("/api/v1/research/monte-carlo?symbol=AAPL&strategy=turtle_trading"
                  "&years=2&simulations=100&date=2024-02-23")
        first = client.get(params)
        second = client.get(params)
    assert first.status_code == second.status_code == 200, first.text
    body = first.json()
    assert body == second.json()
    assert body["sufficient_trades"] is True
    assert body["n_trades"] == 6
    assert len(body["max_drawdowns_pct"]) == 100
    assert body["p95_max_drawdown_pct"] >= body["median_max_drawdown_pct"]


def test_history_endpoints_deduplicate_and_filter_without_rescanning(tmp_path):
    provider = _Provider()
    cache = CacheManager(db_path=str(tmp_path / "history.db"))
    first = (date.today() - timedelta(days=2)).isoformat()
    second = (date.today() - timedelta(days=1)).isoformat()
    for scan_date, price in ((first, 150.0), (second, 152.0)):
        cache.save_signal(scan_date, "AAPL", "weekly_macd_kdj", first, 1,
                          price, 2.0, '{"_action":"open_long","RSI":55}')
    cache.save_signal(second, "AAPL", "spy_ma_breakout", second, 0,
                      152.0, 2.0, "{}")
    cache.record_decision("trade_buy", symbol="AAPL", context={"risk_light": "yellow"})
    cache.record_alert("risk_light", {"level": "yellow"})
    with _client(provider, cache=cache) as client:
        signals = client.get("/api/v1/history/signals?days=7")
        inactive = client.get("/api/v1/history/signals?days=7&only_active=false&action=hold")
        decisions = client.get("/api/v1/history/decisions?days=7&symbol=AAPL")
        alerts = client.get("/api/v1/history/alerts?days=7&alert_type=risk_light")
        invalid = client.get("/api/v1/history/signals?days=999")
    assert signals.status_code == 200, signals.text
    assert signals.json()["event_count"] == 1
    assert signals.json()["items"][0]["confirmations"] == 2
    assert signals.json()["items"][0]["price"] == 152.0
    assert signals.json()["items"][0]["indicators"]["RSI"] == 55
    assert inactive.json()["event_count"] == 1
    assert decisions.json()["counts"] == {"trade_buy": 1}
    assert decisions.json()["by_risk_light"]["yellow"]["trade_buy"] == 1
    assert decisions.json()["attribution"]["n_unmatched"] == 1
    assert alerts.json()["by_type"] == {"risk_light": 1}
    assert invalid.status_code == 422
    cache.close()


def test_operations_reports_quality_and_does_not_acknowledge_splits(tmp_path, monkeypatch):
    provider = _Provider()
    cache = CacheManager(db_path=str(tmp_path / "operations.db"))
    cache.save_metadata("splits_hash", "old-hash")
    cache.record_source_health("test-source", success=True)
    monkeypatch.setattr(cache, "save_metadata", lambda *args: pytest.fail("GET wrote metadata"))
    with _client(provider, cache=cache) as client:
        response = client.get("/api/v1/operations?date=2024-02-23")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data_quality"][0]["symbol"] == "AAPL"
    assert body["data_quality"][0]["data_as_of"] == "2024-02-23"
    assert body["source_health"]["sources"][0]["source"] == "test-source"
    assert body["splits_changed"] is True
    assert cache.load_metadata("splits_hash") == "old-hash"
    cache.close()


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


def test_config_cards_and_strategy_comparison_are_bounded(monkeypatch):
    provider = _Provider()
    monkeypatch.setattr(research, "build_single_backtest", lambda symbol, name, years, target, provider: {
        "data_as_of": "2024-02-23",
        "metrics": {
            "sharpe_ratio": 2.0 if name == "weekly_macd_kdj" else 1.0,
            "total_return_pct": 10.0, "max_drawdown_pct": -5.0,
            "win_rate_pct": 50.0, "total_trades": 3,
        },
    })
    with _client(provider) as client:
        config = client.get("/api/v1/config")
        cards = client.get("/api/v1/decision-cards")
        html = client.get("/api/v1/decision-cards/html")
        invalid_file = client.get("/api/v1/decision-cards/../../watchlist.toml")
        comparison = client.get(
            "/api/v1/research/strategy-comparison?symbol=AAPL&years=2"
            "&strategy=turtle_trading&strategy=weekly_macd_kdj&date=2024-02-23"
        )
        unknown = client.get("/api/v1/research/strategy-comparison?symbol=AAPL&strategy=bad")
    assert config.status_code == 200
    assert config.json()["watchlist"][0]["symbol"] == "AAPL"
    assert "log" not in config.json()["settings"]
    assert cards.status_code == 200
    assert len(cards.json()["files"]) == 3
    assert html.status_code == 200
    assert html.headers["content-type"].startswith("text/html")
    assert invalid_file.status_code in (404, 422)
    assert comparison.status_code == 200, comparison.text
    assert [row["strategy"] for row in comparison.json()["rows"]] == [
        "weekly_macd_kdj", "turtle_trading",
    ]
    assert unknown.status_code == 422


def test_kill_switch_status_reads_atomic_state_and_history(tmp_path):
    cache = CacheManager(db_path=str(tmp_path / "kill-status.db"))
    cache.save_risk_state(
        "kill_switch:state",
        '{"active":true,"reason":"manual","triggered_at":"2024-02-23T12:00:00"}',
    )
    cache.record_alert("kill_switch", {"reason": "manual"})
    with _client(_Provider(), cache=cache) as client:
        response = client.get("/api/v1/kill-switch/status")
    assert response.status_code == 200, response.text
    assert response.json()["active"] is True
    assert response.json()["reason"] == "manual"
    assert response.json()["history"][0]["alert_type"] == "kill_switch"
    cache.close()


def test_decision_summary_operational_state_prefers_matching_snapshot(tmp_path):
    cache = CacheManager(db_path=str(tmp_path / "operational-state.db"))
    target = date(2024, 2, 23)
    cache.save_risk_state("trading_paused", "True")
    cache.save_risk_state("pause_reason", "legacy")
    cache.save_risk_state("risk_operational_snapshot", "not-json")
    assert decision_summary._operational_state(cache, target) == (None, True, "legacy")
    cache.save_risk_state("risk_operational_snapshot", '{"as_of":"2024-02-22","paused":false}')
    assert decision_summary._operational_state(cache, target) == (None, True, "legacy")
    cache.save_risk_state(
        "risk_operational_snapshot",
        '{"as_of":"2024-02-23","paused":false,"pause_reason":""}',
    )
    snapshot, paused, reason = decision_summary._operational_state(cache, target)
    assert snapshot["as_of"] == "2024-02-23"
    assert paused is False and reason == ""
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
