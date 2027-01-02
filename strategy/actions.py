"""Close-price research replay; no orders, sizing, fees or broker state."""

from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from threading import Lock
from types import SimpleNamespace

import pandas as pd

from utils.trade_actions import TradeAction, resolve_action
from .base import BaseStrategy
from .macd_kdj import DailyMACD_KDJ
from .turtle_trading import TurtleTrading


_EXITS = {DailyMACD_KDJ: DailyMACD_KDJ.check_exit, TurtleTrading: TurtleTrading.check_exit}
_ENTRY = BaseStrategy.entry_signal
_FIELDS = ["action", "action_reason", "position_before", "position_after", "entry_index"]


def _builtin(strategy):
    """Custom strategies and replaced callbacks must see the original DataFrame."""
    cls = type(strategy)
    return (cls in _EXITS and getattr(strategy.entry_signal, "__func__", None) is _ENTRY
            and getattr(strategy.check_exit, "__func__", None) is _EXITS[cls])


class _Columns(dict):
    """Cache arrays for the two built-in exits, keeping their rules in one place."""
    def __init__(self, frame):
        self.frame = frame
        self.index = frame.index

    def __missing__(self, name):
        self[name] = column = SimpleNamespace(values=self.frame[name].values)
        return column


class ReplayError(RuntimeError):
    """Explicit native requests must never silently return Python or partial results."""


def require_replay():
    try:
        import pios_core as core
    except (ImportError, OSError) as exc:
        raise ReplayError("Rust replay requires pios_core 0.30.0 or 0.31.0") from exc
    if (getattr(core, "API_VERSION", None) != 1
            or getattr(core, "__version__", None) not in ("0.30.0", "0.31.0")
            or not callable(getattr(core, "close_replay", None))):
        raise ReplayError("Rust replay requires pios_core 0.30.0 or 0.31.0 API 1 with close_replay")
    return core.close_replay


def _native(strategy, df, full):
    if not _builtin(strategy):
        raise ReplayError("Rust replay only supports unmodified DailyMACD_KDJ and TurtleTrading")
    turtle = type(strategy) is TurtleTrading
    if (strategy.long_only == turtle or (not turtle and strategy.uses_weekly_bars)
            or getattr(strategy, "_cur_entry_date", None) is not None
            or not df.index.is_unique or df.index.hasnans):
        raise ReplayError("Rust replay requires fresh daily strategies and unique valid dates")
    replay = require_replay()
    if df.empty:
        return [], None
    try:
        extra = (dict(high=df["High"].values.tolist(), low=df["Low"].values.tolist())
                 if turtle else dict(use_stop=strategy.params.use_atr_stop))
        rows, trail = replay(
            strategy=strategy._strategy_name, minimum=strategy.min_bars,
            multiple=strategy.params.trail_atr_mult, full=full,
            close=df["Close"].values.tolist(), signal=df["Signal"].values.tolist(),
            atr=df["ATR"].values.tolist(), **extra)
        if len(rows) != (len(df) if full else 1):
            raise ValueError("incomplete Rust replay")
        return rows, trail
    except Exception as exc:
        raise ReplayError(f"Rust replay failed: {exc}") from exc


def replay_actions(strategy, df: pd.DataFrame, *, backend="python") -> pd.DataFrame:
    """Resolve four intents using strategy exits and a hypothetical position.

    A close and a new entry cannot occur on the same bar. Repeated entry
    signals do not reset the entry date. Replay a private strategy copy so
    stateful exit implementations cannot affect a later engine run.
    """
    if backend == "rust":
        records, _ = _native(strategy, df, True)
    elif backend == "python":
        records = []
        _run(df, 0, _State(deepcopy(strategy)), records)
    else:
        raise ValueError(f"Unknown replay backend: {backend}")
    return pd.DataFrame(records, index=df.index, columns=_FIELDS)


def latest_action(strategy, df: pd.DataFrame, *, backend="python") -> dict:
    """Replay every bar, keeping only the final state for one-off consumers."""
    if df.empty:
        raise ValueError("Replay requires at least one bar")
    if backend == "rust":
        rows, _ = _native(strategy, df, False)
        return dict(zip(_FIELDS, rows[0], strict=True))
    if backend != "python":
        raise ValueError(f"Unknown replay backend: {backend}")
    return _run(df, 0, _State(deepcopy(strategy)))


@dataclass
class _State:
    strategy: object
    position: int = 0
    entry_index: int | None = None
    entry_price: float = 0.0
    highest: float = 0.0
    lowest: float = 0.0


def _run(df, start, state, records=None, *, save_checkpoint=False, optimize=True):
    strategy = state.strategy
    position, entry_index = state.position, state.entry_index
    entry_price, highest, lowest = state.entry_price, state.highest, state.lowest
    closes = df["Close"].to_numpy(copy=False) if len(df) else ()
    fast = optimize and _builtin(strategy) and "Signal" in df
    if fast:
        columns = _Columns(df)
        signals = columns["Signal"].values
        minimum = strategy.min_bars
        holding = None
    for i in range(start, len(closes)):
        close = closes[i]
        if save_checkpoint and i == len(closes) - 1:
            # Exit rules such as Turtle also carry mutable state.
            checkpoint = _State(deepcopy(strategy), position, entry_index, entry_price, highest, lowest)
        action, reason = TradeAction.HOLD, ""
        before = position
        price = float(close)
        valid = isfinite(price) and price > 0
        if valid and i >= (minimum if fast else strategy.min_bars):
            if position:
                highest = max(highest, price)
                lowest = min(lowest, price)
                if not fast or holding is None:
                    holding = {"direction": "LONG" if position > 0 else "SHORT",
                               "date": df.index[entry_index], "price": entry_price}
                exit_now, reason = strategy.check_exit(
                    columns if fast else df, i, entry_price, highest,
                    lowest_since_entry=lowest, position=holding)
                if exit_now:
                    action = TradeAction.CLOSE_LONG if position > 0 else TradeAction.CLOSE_SHORT
                    position, entry_index = 0, None
                    holding = None
            else:
                signal = int(signals[i]) if fast else strategy.entry_signal(df, i)
                if not fast or signal:
                    action = resolve_action(signal, long_only=strategy.long_only)
                if action != TradeAction.HOLD:
                    position = 1 if action == TradeAction.OPEN_LONG else -1
                    entry_index = i
                    entry_price = highest = lowest = price
                    reason = "entry_signal"
        if records is None and i < len(closes) - 1:
            continue
        row = {
            "action": action.value if valid else None,
            "action_reason": reason if valid else "invalid_price",
            "position_before": before,
            "position_after": position,
            "entry_index": entry_index,
        }
        if save_checkpoint:
            return checkpoint, _State(strategy, position, entry_index, entry_price, highest, lowest), row
        if records is None:
            return row
        records.append(row)


def frame_digest(frame):
    """Fingerprint the full ordered index, schema and values, including indicators."""
    digest = sha256(repr((len(frame), frame.index.dtype, list(frame.dtypes.items()))).encode())
    for series in (frame.index, *(frame[col] for col in frame)):
        values = series.to_numpy(copy=False)
        if values.dtype.hasobject:
            digest.update(repr(values.tolist()).encode())
        else:
            digest.update(values.tobytes())
    return digest.hexdigest()


def _checkpoint(state):
    data = {k: v for k, v in vars(state).items() if k != "strategy"}
    strategy = state.strategy
    # Turtle freezes ATR and tracks intrabar extremes separately from closes.
    if getattr(strategy, "_cur_entry_date", None) is not None:
        data["turtle"] = [strategy._cur_entry_date.isoformat(), strategy._cur_entry_atr,
                          strategy._cur_highest_high, strategy._cur_lowest_low]
    return data


def _resume(strategy, fields):
    strategy = deepcopy(strategy)
    params = fields.copy()
    turtle = params.pop("turtle", None)
    if turtle:
        stamp, strategy._cur_entry_atr, strategy._cur_highest_high, strategy._cur_lowest_low = turtle
        strategy._cur_entry_date = pd.Timestamp(stamp)
    return _State(strategy, **params)


class ReplayCache:
    """Latest action for causal strategies within one fixed configuration."""

    def __init__(self, capacity=128):
        self._entries = OrderedDict()
        self._saved = {}
        self._lock = Lock()
        self._capacity = capacity

    def snapshot(self, section):
        with self._lock:
            saved = {k: v for k, v in self._saved.items() if k[0][0] == section}
            entries = [(k, v) for k, v in self._entries.items() if k[0][0] == section]
        for key, (df, before, after, row) in entries:
            saved[key] = (len(df), frame_digest(df.iloc[:-1]), frame_digest(df),
                          _checkpoint(before), _checkpoint(after), row)
        return list(saved.items())[-self._capacity:]

    def restore(self, records):
        # Keep only data, never load a class or executable object from disk.
        saved = {(tuple(key), cls, params): values for (key, cls, params), values in records}
        with self._lock:
            self._saved.update(saved)

    def latest(self, key, strategy, df):
        if df.empty:
            raise ValueError("Replay requires at least one bar")
        cls = type(strategy)
        key = (key, cls.__module__ + "." + cls.__qualname__, repr(getattr(strategy, "params", None)))
        start, state = 0, None
        with self._lock:
            previous = self._entries.get(key)
            saved = self._saved.get(key)
            if previous:
                old, before, after, row = previous
                n = len(old)
                # Compare all indicators too. Weekly alignment or an adjusted
                # historical price can invalidate previously processed bars.
                if len(df) >= n and df.iloc[:n].equals(old):
                    if len(df) == n:
                        self._entries.move_to_end(key)
                        return row.copy()
                    start, state = n, after
                elif len(df) >= n and df.iloc[:n-1].equals(old.iloc[:-1]):
                    start, state = n - 1, before

        if not previous and saved:
            n, prefix, full, before, after, row = saved
            if len(df) >= n and frame_digest(df.iloc[:n]) == full:
                if len(df) == n:
                    return row.copy()
                start, state = n, _resume(strategy, after)
            elif len(df) >= n and frame_digest(df.iloc[:n-1]) == prefix:
                start, state = n - 1, _resume(strategy, before)

        before, after, row = _run(df, start, deepcopy(state or _State(strategy)), save_checkpoint=True)
        entry = (df.copy(), before, after, row)
        with self._lock:
            self._saved.pop(key, None)
            self._entries[key] = entry
            self._entries.move_to_end(key)
            if len(self._entries) > self._capacity:
                self._entries.popitem(last=False)
        return row.copy()
