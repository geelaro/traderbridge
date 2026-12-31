"""Close-price research replay; no orders, sizing, fees or broker state."""

from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from threading import Lock

import pandas as pd

from utils.trade_actions import TradeAction, resolve_action


def replay_actions(strategy, df: pd.DataFrame) -> pd.DataFrame:
    """Resolve four intents using strategy exits and a hypothetical position.

    A close and a new entry cannot occur on the same bar. Repeated entry
    signals do not reset the entry date. Replay a private strategy copy so
    stateful exit implementations cannot affect a later engine run.
    """
    records = []
    _run(df, 0, _State(deepcopy(strategy)), records)
    return pd.DataFrame(records, index=df.index, columns=[
        "action", "action_reason", "position_before", "position_after", "entry_index",
    ])


def latest_action(strategy, df: pd.DataFrame) -> dict:
    """Replay every bar, keeping only the final state for one-off consumers."""
    if df.empty:
        raise ValueError("Replay requires at least one bar")
    return _run(df, 0, _State(deepcopy(strategy)))


@dataclass
class _State:
    strategy: object
    position: int = 0
    entry_index: int | None = None
    entry_price: float = 0.0
    highest: float = 0.0
    lowest: float = 0.0


def _run(df, start, state, records=None, *, save_checkpoint=False):
    strategy = state.strategy
    position, entry_index = state.position, state.entry_index
    entry_price, highest, lowest = state.entry_price, state.highest, state.lowest
    closes = df["Close"].to_numpy(copy=False) if len(df) else ()
    for i in range(start, len(closes)):
        close = closes[i]
        if save_checkpoint and i == len(closes) - 1:
            # Exit rules such as Turtle also carry mutable state.
            checkpoint = _State(deepcopy(strategy), position, entry_index, entry_price, highest, lowest)
        action, reason = TradeAction.HOLD, ""
        before = position
        price = float(close)
        valid = isfinite(price) and price > 0
        if valid and i >= strategy.min_bars:
            if position:
                highest = max(highest, price)
                lowest = min(lowest, price)
                exit_now, reason = strategy.check_exit(
                    df, i, entry_price, highest,
                    lowest_since_entry=lowest,
                    position={"direction": "LONG" if position > 0 else "SHORT",
                              "date": df.index[entry_index], "price": entry_price},
                )
                if exit_now:
                    action = TradeAction.CLOSE_LONG if position > 0 else TradeAction.CLOSE_SHORT
                    position, entry_index = 0, None
            else:
                action = resolve_action(
                    strategy.entry_signal(df, i), long_only=strategy.long_only,
                )
                if action in (TradeAction.OPEN_LONG, TradeAction.OPEN_SHORT):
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
