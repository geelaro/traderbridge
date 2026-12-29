"""Shared input normalization for return series."""

import numpy as np
import pandas as pd


def clean_returns(returns: pd.Series | None) -> pd.Series:
    """Keep finite numeric observations in their original index order."""
    if not isinstance(returns, pd.Series):
        return pd.Series(dtype=float)
    values = pd.to_numeric(returns, errors="coerce")
    return values.replace([np.inf, -np.inf], np.nan).dropna()
