from datetime import date

import numpy as np
import pandas as pd
import pytest

from api.main import app, get_cache
from api.services import performance, risk_analytics
from analysis.risk_report import Section
from data.cache import CacheManager
from .support import _Provider, _client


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
