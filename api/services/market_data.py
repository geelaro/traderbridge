"""Price-panel loading shared by read-only research and risk services."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def fetch_closes(symbols, start: str, end: str, provider, *, min_samples: int = 2) -> tuple[pd.DataFrame, dict[str, str]]:
    closes = {}
    dates = {}
    for symbol in dict.fromkeys(symbols):
        try:
            frame = provider.get_daily(symbol, start=start, end=end)
        except Exception as exc:
            logger.warning("Market data unavailable for %s: %s", symbol, exc)
            continue
        if frame is None or frame.empty or "Close" not in frame:
            continue
        frame = frame.loc[
            (frame.index >= pd.Timestamp(start)) & (frame.index <= pd.Timestamp(end))
        ].sort_index()
        series = pd.to_numeric(frame["Close"], errors="coerce")
        series = series.replace([np.inf, -np.inf], np.nan).dropna()
        series = series[series > 0]
        if len(series) < min_samples:
            continue
        closes[symbol] = series
        dates[symbol] = pd.Timestamp(series.index[-1]).date().isoformat()
    if not closes:
        return pd.DataFrame(), dates
    return pd.concat(closes, axis=1).sort_index(), dates
