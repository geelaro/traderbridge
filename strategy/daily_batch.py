"""Per-symbol daily scan. No cache survives a change of input frame."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .actions import ReplayError, _builtin, _FIELDS, require_replay
from .base import compute_atr
from .macd_kdj import DailyMACD_KDJ, WeeklyMACD_KDJ
from .turtle_trading import TurtleTrading


DAILY_RULES = {"daily_macd_kdj": DailyMACD_KDJ, "turtle_trading": TurtleTrading}
_CALCULATE = {cls: cls.calculate_indicators for cls in DAILY_RULES.values()}
_COLUMNS = {
    DailyMACD_KDJ: ("MACD", "MACD_signal", "MACD_hist", "K", "D", "J", "ATR"),
    TurtleTrading: ("SMA_short", "SMA_long", "Donchian_upper", "Donchian_lower", "ATR"),
}


def _standard(strategy):
    cls = type(strategy)
    return (cls in _CALCULATE and not strategy.uses_weekly_bars
            and getattr(strategy.calculate_indicators, "__func__", None) is _CALCULATE[cls])


def _atr(frame, period):
    # Preserve pandas' skipna row maximum without materializing a three-column frame.
    high, low, close = (frame[c].values for c in ("High", "Low", "Close"))
    if any(v.dtype != np.float64 for v in (high, low, close)):
        return compute_atr(frame, period)
    tr = high - low
    tr[1:] = np.fmax(tr[1:], np.fmax(abs(high[1:] - close[:-1]), abs(low[1:] - close[:-1])))
    return pd.Series(tr, index=frame.index).ewm(alpha=1 / period, adjust=False).mean()


def python_frame(strategy, frame, weekly, atrs):
    if not _standard(strategy):
        return strategy.calculate_indicators(frame, df_weekly=weekly)
    period = strategy.params.atr_period
    if period not in atrs:
        atrs[period] = _atr(frame, period)
    return strategy.calculate_indicators(frame, _atr=atrs[period])


def require_scan():
    require_replay()
    import pios_core as core
    if core.__version__ != "0.31.0" or not callable(getattr(core, "scan_daily", None)):
        raise ReplayError("Batch indicators require pios_core 0.31.0 with scan_daily")
    return core.scan_daily


def _spec(strategy):
    turtle = type(strategy) is TurtleTrading
    if (not _standard(strategy) or not _builtin(strategy) or strategy.long_only == turtle
            or getattr(strategy, "_cur_entry_date", None) is not None):
        raise ReplayError("Batch scan requires fresh, unmodified daily strategies")
    p = strategy.params
    if turtle:
        periods = [p.short_period, p.long_period, p.channel_period,
                   p.trend_filter_bars if p.trend_filter else 0]
        enabled = p.trend_filter
    else:
        periods = [p.macd_fast, p.macd_slow, p.macd_signal, p.kdj_n, p.kdj_k, p.kdj_d]
        enabled = p.use_atr_stop
    return (strategy._strategy_name, periods, enabled, p.atr_period,
            strategy.min_bars, p.trail_atr_mult)


@dataclass
class BatchResult:
    columns: dict
    signals: list
    actions: list
    signal_first: bool = False

    def frame(self, prices):
        """Only preview callbacks and differential tests need the complete history."""
        if self.signal_first:
            return prices.assign(Signal=self.signals, **self.columns)
        return prices.assign(**self.columns, Signal=self.signals)

    def latest(self):
        return dict(zip(_FIELDS, self.actions[-1], strict=True))


def scan_daily(frame, strategies, *, full=False):
    """Compute one entire ordered batch, including replay, in one extension call."""
    scan = require_scan()
    try:
        if frame.empty or not frame.index.is_unique or frame.index.hasnans:
            raise ValueError("nonempty daily prices and unique valid dates required")
        prices = {}
        for col in ("Close", "High", "Low"):
            values = frame[col].values
            if values.dtype != np.float64:
                raise ValueError(f"{col} must be float64 for exact indicator parity")
            prices[col.lower()] = values.tolist()
        raw = scan(**prices, requests=[_spec(s) for s in strategies], full=full)
        size = len(frame) if full else 1
        results = []
        for strategy, (items, signals, actions) in zip(strategies, raw, strict=True):
            columns = dict(items)
            if (tuple(columns) != _COLUMNS[type(strategy)] or len(signals) != size
                    or len(actions) != size or any(len(c) != size for c in columns.values())
                    or len(actions[-1]) != len(_FIELDS)):
                raise ValueError("incomplete batch output")
            results.append(BatchResult(columns, signals, actions))
        return results
    except Exception as exc:
        raise ReplayError(f"Rust daily scan failed: {exc}") from exc


def scan_weekly(frame, weekly, strategy, *, full=False):
    """Use the same indicator kernel on weekly bars, then replay on daily closes."""
    if (type(strategy) is not WeeklyMACD_KDJ or not strategy.uses_weekly_bars
            or not strategy.long_only or weekly is None or weekly.empty
            or not frame.index.is_unique or not frame.index.is_monotonic_increasing
            or frame["Close"].dtype != np.float64):
        raise ReplayError("Weekly scan requires ordered daily prices and weekly bars")
    # The two aliases share MACDKDJStrategy. Do not bypass custom callbacks.
    params = strategy.params
    rule = DailyMACD_KDJ(**{**vars(params), "freq": "D"})
    for name in ("calculate_indicators", "entry_signal", "check_exit"):
        if getattr(getattr(strategy, name), "__func__", None) is not getattr(type(rule), name):
            raise ReplayError("Unsupported weekly strategy callback")
    try:
        # Weekly actions are deliberately discarded. Mapping those actions to
        # days would change warmup, repeated entries and stop-loss timing.
        result, = scan_daily(weekly, [rule], full=True)
        # Never use a partially formed future week. Index -1 is the seed slot.
        indices = weekly.index.get_indexer(frame.index, method="ffill")
        signals = np.asarray([*result.signals, 0])[indices].tolist()
        atr = np.asarray([*result.columns["ATR"], 0.])[indices]
        if np.isnan(atr).any():
            atr = pd.Series(atr).ffill().fillna(0.).to_numpy()
        actions, _ = require_replay()(
            strategy="daily_macd_kdj", minimum=strategy.min_bars,
            multiple=params.trail_atr_mult, use_stop=params.use_atr_stop,
            close=frame["Close"].values.tolist(), signal=signals, atr=atr.tolist(), full=full)
        if len(actions) != (len(frame) if full else 1) or len(actions[-1]) != len(_FIELDS):
            raise ValueError("incomplete weekly replay")
        if not full:
            indices, signals, atr = indices[-1:], signals[-1:], atr[-1:]
        # Match the weekly-to-daily DataFrame column order, including before
        # the first weekly observation (NaN indicators, zero signal and ATR).
        columns = {key: np.asarray([*result.columns[key], np.nan])[indices].tolist()
                   for key in ("K", "D", "J", "MACD", "MACD_signal", "MACD_hist")}
        columns["ATR"] = atr.tolist()
        return BatchResult(columns, signals, actions, signal_first=True)
    except Exception as exc:
        raise ReplayError(f"Rust weekly scan failed: {exc}") from exc
