from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from api.services import research, research_extra, research_views
from .support import _Provider, _client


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
