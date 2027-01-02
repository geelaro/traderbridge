"""Offline rotating comparison. Run python -m tests.benchmark_replay via Pipenv."""
import argparse
from contextlib import ExitStack, redirect_stdout
import io
import json
import logging
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter

from tests.benchmark_project import digest, memory, MIB

BACKENDS = ("generic", "python", "rust")
SCAN_BACKENDS = ("python", "rust", "fused")
CASES = ("scan", "daily", "turtle", "table")
MARKET = ("market", "market-daily", "market-active")


def workload(case, backend, size, stack):
    from functools import partial
    from unittest.mock import patch
    from tests.conftest import make_ohlcv
    from tests.project_workloads import Prices
    from strategy import actions, signal_scanner, DailyMACD_KDJ, TurtleTrading

    if backend == "generic":
        # Preserve the original DataFrame/callback path as the common reference.
        stack.enter_context(patch.object(actions, "_run", partial(actions._run, optimize=False)))
        backend = "python"
    if case in ("scan", "batch"):
        source = Prices(size)
        config = dict(watchlist=[dict(symbol=s, active="daily_macd_kdj", monitor=["turtle_trading"])
                                 for s in source.frames])

        def run():
            scanner = (signal_scanner.SignalScanner(
                source, indicator_backend="rust", replay_backend="rust")
                if backend == "fused" else signal_scanner.SignalScanner(source, replay_backend=backend))
            return scanner.scan(config, target_date=source.end)

        def check(rows):
            assert len(rows) == size * 2
            return digest(rows)
        return run, check

    if case == "table":
        bars = make_ohlcv(2000)
        frames = [(s, s.calculate_indicators(bars)) for s in (DailyMACD_KDJ(), TurtleTrading())]
        return (lambda: [actions.replay_actions(s, df, backend=backend) for s, df in frames],
                lambda tables: [actions.frame_digest(table) for table in tables])

    strategy = DailyMACD_KDJ() if case == "daily" else TurtleTrading()
    frames = [strategy.calculate_indicators(df) for df in Prices(size).frames.values()]
    return lambda: [actions.latest_action(strategy, df, backend=backend) for df in frames], digest


def worker(case, backend, args):
    with tempfile.TemporaryDirectory(prefix="tb-replay-") as folder, ExitStack() as stack:
        tempfile.tempdir = folder
        os.environ.update(TRADERBRIDGE_LOG_DIR=str(Path(folder) / "logs"),
                          TRADERBRIDGE_DB=str(Path(folder) / "benchmark.db"))
        stack.callback(logging.shutdown)
        with redirect_stdout(io.StringIO()):
            from utils.bootstrap import setup_runtime
            setup_runtime()
            if case in MARKET:
                from tests.market_scan import workload as market_workload
                run, check = market_workload(case, backend, args.market_date, args.market_db)
            else:
                run, check = workload(case, backend, args.symbols, stack)
        print(json.dumps(dict(start=memory()[0] / MIB)), flush=True)
        for line in sys.stdin:
            with redirect_stdout(io.StringIO()):
                start = perf_counter()
                rows = run()
                ms = (perf_counter() - start) * 1000
                peak = memory()[1] / MIB
                result = check(rows)
                del rows
            print(json.dumps(dict(ms=ms, peak=peak, check=result)), flush=True)


def compare(case, args, stream):
    backends = SCAN_BACKENDS if case == "batch" else BACKENDS
    if case in MARKET:
        backends = ("python", "auto")
    samples = {b: [] for b in backends}
    starts = {}
    with ExitStack() as stack:
        workers = {}
        for backend in backends:
            cmd = [sys.executable, "-m", "tests.benchmark_replay", "--worker", case, backend,
                   "--symbols", str(args.symbols)]
            if case in MARKET:
                cmd.extend(["--market-date", args.market_date, "--market-db", args.market_db])
            child = stack.enter_context(subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                                         stdout=subprocess.PIPE, text=True))
            workers[backend] = child
            starts[backend] = json.loads(child.stdout.readline())["start"]
        reference = None
        for i in range(args.repeat + 1):
            offset = i % len(backends)
            for backend in backends[offset:] + backends[:offset]:
                child = workers[backend]
                print("go", file=child.stdin, flush=True)
                row = json.loads(child.stdout.readline())
                if reference is None:
                    reference = row["check"]
                if reference != row["check"]:
                    raise AssertionError(f"output mismatch: {case} {backend} round {i}")
                samples[backend].append(row)
                size = row["check"]["symbols"] if case in MARKET else args.symbols
                print(json.dumps(dict(case=case, symbols=size, backend=backend, round=i,
                                      start=starts[backend], **row)), file=stream, flush=True)
        for child in workers.values():
            child.stdin.close()
            if child.wait():
                raise RuntimeError("benchmark worker failed")

    for backend, rows in samples.items():
        times = sorted(s["ms"] for s in rows[1:])
        p95 = times[math.ceil(.95 * len(times)) - 1] if len(times) >= 20 else None
        print(case, backend, "first/p50/p95 ms, RSS/peak MiB",
              *(round(x, 3) if x is not None else "-" for x in
                (rows[0]["ms"], median(times), p95, starts[backend], max(s["peak"] for s in rows))),
              flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    parser.add_argument("--symbols", type=int, default=20)
    parser.add_argument("--repeat", type=int, default=30)
    parser.add_argument("--cases", choices=(*CASES, "batch", *MARKET), nargs="+", default=CASES)
    parser.add_argument("--market-date")
    parser.add_argument("--market-db", default="trading_data.db")
    parser.add_argument("--out", type=Path, default=Path("reports/replay.jsonl"))
    args = parser.parse_args()
    if args.repeat < 1 or args.symbols < 1:
        parser.error("positive repeat and symbols required")
    if not args.market_date and any(c in MARKET for c in args.cases):
        parser.error("--market-date is required for market scans")
    if args.worker:
        return worker(*args.worker, args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as stream:
        for case in args.cases:
            compare(case, args, stream)


if __name__ == "__main__":
    main()
