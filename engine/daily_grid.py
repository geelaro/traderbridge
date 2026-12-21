"""Optional offline Rust backend for the default daily MACD/KDJ grid only."""
from functools import lru_cache
import math
from pathlib import Path
import struct
import subprocess
import sys

import numpy as np
import pandas as pd

from engine.trader import BacktestEngine, Trade
from strategy.base import compute_atr, compute_kdj, compute_macd
from strategy.macd_kdj import DailyMACD_KDJ, kdj_cross_up, macd_cross_down


BINARY = (Path(__file__).resolve().parents[1] / "native" / "daily_grid" / "target"
          / "release" / ("tb-daily-grid.exe" if sys.platform == "win32" else "tb-daily-grid"))
_MAGIC = b"TBG1"
_TRADE = struct.Struct("<IIQddB")
_REASONS = {1: "移动止损", 2: "MACD死叉", 3: "回测结束"}


def require_binary():
    if not BINARY.is_file():
        raise RuntimeError("Rust grid unavailable. Run cargo build --release "
                           "--manifest-path native/daily_grid/Cargo.toml")


def daily_grid(df, combinations, capital):
    """Yield (params, result) in grid order. One subprocess per training window."""
    require_binary()
    if not math.isfinite(capital) or capital <= 0:
        raise ValueError("Rust grid requires positive finite capital")
    prices = df[["Open", "High", "Low", "Close"]]
    values = prices.to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("Rust grid requires positive finite OHLC prices")

    # Cache only within this window. Indicator functions add columns in place.
    @lru_cache(maxsize=None)
    def entries(n, k, d):
        return kdj_cross_up(compute_kdj(prices.copy(), n, k, d)).to_numpy(dtype=np.uint8)

    @lru_cache(maxsize=None)
    def exits(fast, slow, signal):
        return macd_cross_down(compute_macd(prices.copy(), fast, slow, signal)).to_numpy()

    atr = compute_atr(prices, DailyMACD_KDJ().params.atr_period)
    cases = []
    payload = bytearray()
    for params in combinations:
        if params.keys() - {"macd_fast", "macd_slow", "macd_signal", "kdj_n", "kdj_k",
                            "kdj_d", "trail_atr_mult"}:
            raise ValueError("Unsupported daily MACD/KDJ grid parameters")
        strategy = DailyMACD_KDJ(**params)
        start = strategy.min_bars
        if start >= len(df):
            continue  # Python skips combinations with no equity history.
        p = strategy.params
        signal = entries(p.kdj_n, p.kdj_k, p.kdj_d).copy()
        signal[exits(p.macd_fast, p.macd_slow, p.macd_signal)] = 2
        payload.extend(struct.pack("<Iddd", start, p.risk_per_trade,
                                   p.max_position_pct, p.trail_atr_mult))
        payload.extend(signal.tobytes())
        cases.append((params, start))
    if not cases:
        return

    engine = BacktestEngine(initial_capital=capital)
    header = struct.pack("<4sIIddd", _MAGIC, len(df), len(cases), capital,
                         engine.commission_rate, engine.slippage_pct)
    columns = b"".join(col.to_numpy(dtype="<f8").tobytes()
                       for col in (prices["Open"], prices["Close"], atr))
    result = subprocess.run([str(BINARY)], input=header + columns + payload,
                            stdout=subprocess.PIPE, check=True)
    data = result.stdout
    if not data.startswith(_MAGIC):
        raise RuntimeError("Incompatible Rust grid binary")
    offset = len(_MAGIC)
    dates = list(df.index)
    # Match the Python engine's inferred date dtype, name and frequency once.
    date_index = pd.Index(dates, name="date")
    benchmark = prices["Close"].pct_change(fill_method=None).dropna()
    for params, start in cases:
        curve = np.frombuffer(data, dtype="<f8", count=len(df) - start, offset=offset)
        offset += curve.nbytes
        count, = struct.unpack_from("<I", data, offset)
        offset += 4
        engine.reset()
        # Own only this curve, so keeping one result doesn't pin the whole subprocess output.
        equity = pd.Series(curve, index=date_index[start:], name="equity", dtype=float, copy=True)
        for _ in range(count):
            entry, exit_idx, qty, buy, sell, reason = _TRADE.unpack_from(data, offset)
            offset += _TRADE.size
            engine.trades.append(Trade(dates[entry], dates[exit_idx], buy, sell, qty,
                                       (sell - buy) * qty, (sell / buy - 1) * 100,
                                       _REASONS[reason]))
        yield params, engine.result_from_curve(equity, benchmark)
    if offset != len(data):
        raise RuntimeError("Unexpected Rust grid output length")
