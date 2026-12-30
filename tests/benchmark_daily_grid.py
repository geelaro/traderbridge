"""Offline full-grid comparison. Run with pipenv run python -m tests.benchmark_daily_grid."""
import argparse
from contextlib import redirect_stdout
import io
import itertools
from statistics import median
from time import perf_counter
from unittest.mock import patch

import pandas as pd

from tests.conftest import make_ohlcv
from utils.bootstrap import setup_runtime

setup_runtime()

from engine import optimize
from engine.daily_grid import daily_grid
from engine.trader import BacktestEngine
from engine.windows import BacktestWindow
from strategy.macd_kdj import DailyMACD_KDJ, DailyMACDKDJParams


def measure(frame, backend):
    with patch.object(optimize, "DataProvider") as source, \
            patch.object(optimize, "tqdm", lambda rows, **kw: rows), \
            redirect_stdout(io.StringIO()):
        source.return_value.get_daily.return_value = frame
        start = perf_counter()
        # Synthetic fixtures may extend past today. Always measure the requested bar count.
        rows = optimize.grid_search(
            "daily_macd_kdj", "SYNTHETIC", start=frame.index[0].date().isoformat(),
            end=frame.index[-1].date().isoformat(), top_n=2187, backend=backend,
        )
        elapsed = perf_counter() - start
    if len(rows) != 2187:
        raise AssertionError(f"{backend} returned {len(rows)} combinations")
    return rows, elapsed


def verify_paths(frame):
    """Compare both searches against uncached public strategy calls, one case at a time."""
    window = BacktestWindow(frame.index[0].date().isoformat(), frame.index[-1].date().isoformat())
    grid = DailyMACDKDJParams.grid

    def combinations():
        for values in itertools.product(*grid.values()):
            yield dict(zip(grid, values))

    cached = optimize._python_grid(window, frame, "daily_macd_kdj", DailyMACD_KDJ, 10000, combinations())
    native = daily_grid(frame, combinations(), 10000)
    points = trades = cases = 0
    for params, py, rs in zip(combinations(), cached, native, strict=True):
        strategy = DailyMACD_KDJ(**params)
        engine = BacktestEngine()
        expected = engine.get_result(engine.run(strategy, strategy.calculate_indicators(frame)))
        for backend, (actual_params, actual) in [("python", py), ("rust", rs)]:
            if actual_params != params or actual.trades != expected.trades:
                raise AssertionError(f"{backend} parameter or fill mismatch for {params}")
            pd.testing.assert_series_equal(actual.equity_curve, expected.equity_curve,
                                           check_exact=True, obj=f"{backend} equity for {params}")
        cases += 1
        trades += len(expected.trades)
        points += len(expected.equity_curve)
    print(f"{cases} cases: {trades} trades and {points} equity points match both backends", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bars", nargs="+", type=int, default=[300, 750, 2000])
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--verify-paths", action="store_true",
                        help="Also compare all fills and daily equity against the uncached strategy")
    args = parser.parse_args()
    if args.repeat < 1 or min(args.bars) < 37:
        parser.error("Need at least one run and 37 bars for the complete grid")
    for n in args.bars:
        frame = make_ohlcv(n, seed=42)
        if args.verify_paths:
            verify_paths(frame)
        times = {"python": [], "rust": []}
        for i in range(args.repeat):
            result = {}
            for backend in list(times)[::1 if i % 2 == 0 else -1]:
                result[backend], seconds = measure(frame, backend)
                times[backend].append(seconds)
            for rank, (py, rs) in enumerate(zip(result["python"], result["rust"]), 1):
                if py != rs:
                    raise AssertionError(f"Mismatch at rank {rank}: {py} vs {rs}")
        py_time, rust_time = map(median, times.values())
        print(f"{n} bars, 2187 exact matches, Python {py_time:.3f}s, "
              f"Rust {rust_time:.3f}s, speedup {py_time / rust_time:.2f}x", flush=True)


if __name__ == "__main__":
    main()
