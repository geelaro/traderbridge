"""Inclusive date bounds for source bars and resampled strategy output."""
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class BacktestWindow:
    start: str
    end: str

    def clip(self, bars: pd.DataFrame) -> pd.DataFrame:
        """Reject ambiguous execution order and exclude unfinished period labels."""
        if bars.empty:
            return bars
        index = bars.index
        if not isinstance(index, pd.DatetimeIndex) or not index.is_monotonic_increasing or not index.is_unique:
            raise ValueError("Backtest dates must be unique and increasing")
        start = pd.Timestamp(self.start, tz=index.tz)
        end = pd.Timestamp(self.end, tz=index.tz)
        if index[0] >= start and index[-1] <= end:
            return bars
        return bars.loc[start:end]

    def daily(self, bars: pd.DataFrame) -> pd.DataFrame:
        """Slice before calculating indicators so each window warms up independently."""
        return self.clip(bars).dropna(subset=["Open", "High", "Low", "Close"])
