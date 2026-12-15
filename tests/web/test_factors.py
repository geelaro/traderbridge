from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd

from api.services import research, research_factor
from .support import _Provider, _client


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
