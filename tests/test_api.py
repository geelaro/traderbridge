"""HTTP contract and read-only boundaries for the new local dashboard API."""

from datetime import date

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api.main import app, get_config, get_provider
from api.services import today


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


def _client(provider):
    app.dependency_overrides[get_config] = _config
    app.dependency_overrides[get_provider] = lambda: provider
    return TestClient(app)


def test_market_state_contract_uses_historical_vix(monkeypatch):
    provider = _Provider()
    monkeypatch.setattr(today, "get_realtime_vix", lambda: (_ for _ in ()).throw(
        AssertionError("historical requests must not use realtime VIX")
    ))
    with _client(provider) as client:
        response = client.get("/api/v1/market-state?date=2024-02-23")
    assert response.status_code == 200
    body = response.json()
    assert body["target_date"] == "2024-02-23"
    assert body["vix_source"] == "eod"
    assert [item["symbol"] for item in body["benchmarks"]] == ["SPY", "QQQ", "CN"]
    assert body["benchmarks"][0]["as_of"] == "2024-02-23"
    assert body["vix_eod_as_of"] == "2024-02-23"
    assert body["benchmarks"][2]["sentiment"]["score"] is not None
    assert body["trend"][-1]["date"] == "2024-02-23"
    assert len(body["trend"]) == 90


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
        def __init__(self, provider_arg, cache, lookback_years):
            assert provider_arg is provider
            assert cache is None
            assert lookback_years == 3

        def scan(self, config, target_date):
            return [{
                "symbol": "AAPL", "name": "Apple",
                "strategy": "weekly_macd_kdj", "signal": 1,
                "action": "open_long", "action_reason": "test",
                "price": 162.0, "atr": 3.5, "bar_date": target_date,
                "indicators": {"RSI": 55.2},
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


def test_api_has_no_mutating_routes():
    assert all(
        route.methods <= {"GET", "HEAD"}
        for route in app.routes if route.path.startswith("/api/v1/")
    )
