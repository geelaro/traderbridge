import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from api.main import app, get_cache, get_config, get_provider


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
