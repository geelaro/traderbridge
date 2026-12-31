"""Offline strategy workload. Run with pipenv run python -m tests.benchmark_strategy_work."""
from contextlib import redirect_stdout
from dataclasses import asdict
from io import StringIO
from statistics import median
from time import perf_counter
import tracemalloc

from utils.bootstrap import setup_runtime

setup_runtime()

import numpy as np
import pandas as pd

from engine.portfolio import Leg, PortfolioBacktest
from strategy.signal_scanner import SignalScanner


class Prices:
    def __init__(self):
        self.calls = 0
        rng = np.random.default_rng(42)
        close = 100 * np.exp(rng.normal(0.0005, 0.025, 600).cumsum())
        self.bars = pd.DataFrame(
            dict(Open=close * 0.99, High=close * 1.02, Low=close * 0.98, Close=close, Volume=100000),
            index=pd.bdate_range("2022-01-03", periods=len(close), name="date"),
        )
        self.start, self.end = self.bars.index[[0, -1]].strftime("%Y-%m-%d")

    def get_daily(self, symbol, start, end):
        self.calls += 1
        return self.bars.loc[start:end].copy()


def scan(prices):
    items = [dict(symbol=f"S{i}", active="rsi2_mean_reversion", monitor=["turtle_trading"])
             for i in range(10)]
    items.append(dict(symbol="SPY", active="weekly_macd_kdj", monitor=["weekly_macd"]))
    return SignalScanner(prices).scan({"watchlist": items}, target_date=prices.end)


def portfolio(prices):
    legs = [Leg(symbol, strategy) for symbol in ("AAA", "BBB")
            for strategy in ("rsi2_mean_reversion", "turtle_trading", "weekly_macd")]
    engine = PortfolioBacktest(legs, max_participation_rate=0.01)
    with redirect_stdout(StringIO()):
        result = engine.run(prices.start, prices.end, prices)
    return asdict(result)


def measure(work):
    prices = Prices()
    expected = work(prices)
    calls = prices.calls
    times = []
    for _ in range(5):
        start = perf_counter()
        result = work(prices)
        times.append(1000 * (perf_counter() - start))
        assert result == expected
    tracemalloc.start()
    try:
        result = work(prices)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert result == expected
    print(f"{work.__name__}: {calls} reads, median {median(times):.1f} ms, peak {peak/1024:.0f} KiB")


if __name__ == "__main__":
    measure(scan)
    measure(portfolio)
