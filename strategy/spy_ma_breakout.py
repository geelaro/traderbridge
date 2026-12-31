"""SPY MA filter + N-day high breakout + ATR take-profit + MA stop-loss.

Long-only by design.

- Macro gate:  SPY > SPY_MA (block entries when unavailable or at/below MA)
- Entry:       Close > MA  AND  Close == N-day high
- Exit:
    Take-profit:  Close >= entry + ATR × N
    Stop-loss:    Close < MA (trend invalidated)
"""

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import pandas as pd

from .base import BaseStrategy, StrategyParams, compute_atr, register
from utils import get_logger as _get_logger

_spy_logger = _get_logger("strategy.spy_ma_breakout")


@dataclass(frozen=True)
class SPYMABreakoutParams(StrategyParams):
    ma_period: int = 200
    high_period: int = 20
    atr_period: int = 14
    take_profit_atr_mult: float = 4.0
    risk_per_trade: float = 0.02
    max_position_pct: float = 0.95

    grid = {
        "ma_period": [60, 120, 200],
        "high_period": [10, 20, 30],
        "take_profit_atr_mult": [2.0, 3.0, 4.0, 5.0],
    }

    def validate(self):
        if self.ma_period < 20:
            raise ValueError("ma_period must be >= 20")
        if self.high_period < 5:
            raise ValueError("high_period must be >= 5")
        if self.take_profit_atr_mult <= 0:
            raise ValueError("take_profit_atr_mult must be > 0")


@register("spy_ma_breakout")
class SPYMABreakout(BaseStrategy):
    """SPY macro filter + MA trend + N-day breakout + stop-loss + take-profit (long-only).

    Entry
    -----
    SPY filter:   SPY > SPY_MA            (broad market uptrend gate)
    Long:         Close > MA  AND  Close == N-day high

    Exit
    ----
    Take-profit:  Close >= entry + ATR × N
    Stop-loss:    Close < MA (trend broken)
    """

    uses_weekly_bars = False
    regime = "trend"
    long_only = True

    params: SPYMABreakoutParams

    def __init__(self, spy_df: pd.DataFrame = None, **kwargs):
        super().__init__(SPYMABreakoutParams(**kwargs))
        self._spy_df = spy_df

    @staticmethod
    def load_spy_history(index: pd.DatetimeIndex, ma_period: int) -> pd.DataFrame:
        """Fetch the macro filter's warmup plus the requested sessions."""
        from data import DataProvider
        start = index.min() - pd.Timedelta(days=ma_period * 2)
        try:
            spy = DataProvider().get_daily("SPY", start=str(start.date()), end=str(index.max().date()))
        except Exception as exc:
            _spy_logger.warning("SPY 获取失败，暂停开仓：%s", exc)
            return pd.DataFrame()
        return spy if spy is not None else pd.DataFrame()

    def _macro_gate(self, index: pd.DatetimeIndex) -> pd.Series:
        """Missing SPY sessions cannot authorize new entries, even after a bullish day."""
        unknown = pd.Series(pd.NA, index=index, dtype="boolean")
        if index.empty:
            return unknown
        spy = self._spy_df
        if spy is None:
            spy = self.load_spy_history(index, self.params.ma_period)
        if spy.empty or "Close" not in spy:
            return unknown
        close = pd.to_numeric(spy["Close"], errors="coerce").sort_index()
        close = close[~close.index.duplicated(keep="last")]
        close = close.where((close > 0) & (close < float("inf")))
        average = close.rolling(self.params.ma_period).mean()
        return close.gt(average).astype("boolean").where(average.notna()).reindex(index)

    @property
    def min_bars(self) -> int:
        return self.params.ma_period + self.params.high_period + 5

    # -- indicators ---------------------------------------------------------

    def calculate_indicators(
        self, df: pd.DataFrame, df_weekly: pd.DataFrame = None,
    ) -> pd.DataFrame:
        df = df.copy()
        p = self.params

        df["MA"] = df["Close"].rolling(p.ma_period).mean()
        df["N_day_high"] = df["Close"].rolling(p.high_period).max()
        df["ATR"] = compute_atr(df, p.atr_period)

        gate = self._macro_gate(df.index)
        df["SPY_available"] = gate.notna()
        df["SPY_pass"] = gate.fillna(False).astype(bool)
        if len(df) and not df["SPY_available"].iloc[-1]:
            _spy_logger.warning("SPY 当日行情或均线样本不足，暂停开仓，保留退出判断")
        buy = (df["Close"] > df["MA"]) & (df["Close"] == df["N_day_high"])
        df["Signal"] = (buy & df["SPY_pass"]).astype(int)

        return df

    # -- sizing -------------------------------------------------------------

    def position_size(self, capital: float, price: float, atr: float) -> int:
        return self._risk_budget_size(capital, price, atr,
            self.params.risk_per_trade, 2.0,
            self.params.max_position_pct)

    # -- exit: take-profit + MA stop-loss -----------------------------------

    def check_exit(
        self,
        df: pd.DataFrame,
        i: int,
        entry_price: float,
        highest_since_entry: float,
        lowest_since_entry: Optional[float] = None,
        position: Optional[Dict] = None,
    ) -> Tuple[bool, str]:
        price = float(df["Close"].values[i])
        atr = float(df["ATR"].values[i])
        ma = float(df["MA"].values[i])

        if price >= entry_price + atr * self.params.take_profit_atr_mult:
            return True, "动态止盈"
        if price < ma:
            return True, "MA止损"
        return False, ""
