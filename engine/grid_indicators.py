"""Window-local reuse of the existing MACD/KDJ strategy's execution inputs."""
from functools import lru_cache

import numpy as np

from strategy.base import compute_atr, compute_kdj, compute_macd
from strategy.macd_kdj import kdj_cross_up, macd_cross_down


class MACDKDJInputs:
    """Bind indicator caches to a single price frame, never to a symbol alone."""

    def __init__(self, prices):
        # The built-in grid has 27 distinct keys for each crossover. Bound
        # custom grids too. Only the masks, not full indicator frames, survive.
        @lru_cache(maxsize=32)
        def entries(n, k, d):
            return kdj_cross_up(compute_kdj(prices.copy(), n, k, d)).to_numpy(dtype=np.int8)

        @lru_cache(maxsize=32)
        def exits(fast, slow, signal):
            return macd_cross_down(compute_macd(prices.copy(), fast, slow, signal)).to_numpy()

        @lru_cache(maxsize=4)
        def atr(period):
            return compute_atr(prices, period)

        self.prices = prices
        self._entries = entries
        self._exits = exits
        self.atr = atr

    def signals(self, params, exit_code=-1):
        signal = self._entries(params.kdj_n, params.kdj_k, params.kdj_d).copy()
        # Same-bar MACD exit takes precedence over the KDJ entry.
        signal[self._exits(params.macd_fast, params.macd_slow, params.macd_signal)] = exit_code
        return signal

    def execution_frame(self, params):
        return self.prices.assign(ATR=self.atr(params.atr_period), Signal=self.signals(params))
