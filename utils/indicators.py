"""OHLCV indicators shared by market classification and trading strategies."""
import numpy as np
import pandas as pd


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Welles Wilder ATR via EMA smoothing."""
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [
            df["High"] - df["Low"],
            (df["High"] - prev_close).abs(),
            (df["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False).mean()


def compute_bollinger(
    df: pd.DataFrame, period: int = 20, std_mult: float = 2.0
) -> pd.DataFrame:
    """Add BB_mid / BB_upper / BB_lower / BB_width columns to *df*."""
    df["BB_mid"] = df["Close"].rolling(period).mean()
    bb_std = df["Close"].rolling(period).std()
    df["BB_upper"] = df["BB_mid"] + std_mult * bb_std
    df["BB_lower"] = df["BB_mid"] - std_mult * bb_std
    df["BB_width"] = (df["BB_upper"] - df["BB_lower"]) / df["BB_mid"].replace(0, np.nan)
    return df


def compute_adx(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    """Add ADX / +DI / -DI / ATR columns to *df* (Wilder smoothing via EMA).

    Includes ATR so callers don't need a separate ``compute_atr()`` call.
    """
    high_diff = df["High"].diff()
    low_diff = -df["Low"].diff()
    plus_dm = pd.Series(
        (high_diff > low_diff) & (high_diff > 0), index=df.index
    ).astype(float) * high_diff
    plus_dm = plus_dm.clip(lower=0)
    minus_dm = pd.Series(
        (low_diff > high_diff) & (low_diff > 0), index=df.index
    ).astype(float) * low_diff
    minus_dm = minus_dm.clip(lower=0)

    atr_s = compute_atr(df, period).replace(0, np.nan).clip(lower=1e-8)
    df["ATR"] = atr_s
    plus_di = 100 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_s
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_s

    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    df["ADX"] = dx.ewm(alpha=1 / period, adjust=False).mean()
    df["+DI"] = plus_di
    df["-DI"] = minus_di
    return df
