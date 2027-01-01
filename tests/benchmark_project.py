"""Isolated, offline project benchmarks. See docs/performance-baseline.md."""
import argparse
from contextlib import ExitStack, redirect_stdout
import csv
import ctypes
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
import tempfile
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

MIB = 1024 * 1024


def windows_memory(handle):
    from ctypes import wintypes as wt

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("faults", wt.DWORD)] + [
            (name, ctypes.c_size_t) for name in
            ("peak", "rss", "a", "b", "c", "d", "e", "f")
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(
            wt.HANDLE(handle), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return counters.rss, counters.peak


def memory():
    if sys.platform == "win32":
        return windows_memory(-1)
    fields = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines()
                  if ":" in line)
    return tuple(int(fields[k].split()[0]) * 1024 for k in ("VmRSS", "VmHWM"))


def grid_case(size, backend, stats):
    from tests.benchmark_daily_grid import measure, make_ohlcv
    from unittest.mock import patch

    frame = make_ohlcv(size, seed=42)

    class Child(subprocess.Popen):
        def communicate(self, *args, **kwargs):
            start = perf_counter()
            result = super().communicate(*args, **kwargs)
            stats["ipc_ms"] += (perf_counter() - start) * 1000
            stats["children"] += 1
            if sys.platform == "win32":
                peak = windows_memory(int(self._handle))[1]
            else:
                import resource
                peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
            stats["child_peak"] = max(stats["child_peak"], peak)
            return result

    def run():
        with patch.object(subprocess, "Popen", Child):
            return measure(frame, backend)[0]

    return run


def digest(value):
    raw = json.dumps(value, default=lambda x: vars(x), sort_keys=True, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def worker(case, repeat, root, resources):
    from utils.bootstrap import setup_runtime
    setup_runtime()
    name, _, count = case.partition("-")
    size = int(count or 0)
    stats = dict(ipc_ms=0., children=0, child_peak=0)
    if name in ("python", "rust"):
        run = grid_case(size, name, stats)
    else:
        from tests.project_workloads import workload
        run = workload(name, size, root, resources)
    rss, before = memory()
    samples = []
    reference = None
    for _ in range(repeat):
        if hasattr(run, "prepare"):
            run.prepare()
        parts = getattr(run, "parts", {})
        parts.clear()
        stats.update(ipc_ms=0., children=0, child_peak=0)
        cpu, start = process_time(), perf_counter()
        result = run()
        elapsed, used = perf_counter() - start, process_time() - cpu
        peak = memory()[1]
        sample = dict(ms=round(elapsed * 1000, 4), cpu_ms=round(used * 1000, 4),
                      peak_mib=round(peak / MIB, 3))
        if parts:
            sample["parts_ms"] = {k: round(v, 3) for k, v in parts.items()}
        if stats["children"]:
            sample.update(children=stats["children"], ipc_ms=round(stats["ipc_ms"], 3),
                          child_peak_mib=round(stats["child_peak"] / MIB, 3))
        samples.append(sample)
        if name in ("python", "rust"):
            current = digest(result)
        else:
            current = result
        if reference is not None and current != reference:
            raise AssertionError(f"Unstable result: {case}")
        reference = current
        del result
    return dict(case=case, start_mib=round(rss / MIB, 3), setup_peak_mib=round(before / MIB, 3),
                samples=samples, check=reference)


def isolate(case, repeat):
    with TemporaryDirectory(prefix="tb-bench-") as folder:
        root = Path(folder)
        # Tests' shared OHLCV factory also sets up an isolated fixture directory.
        tempfile.tempdir = folder
        os.environ.update(TRADERBRIDGE_DB=str(root / "benchmark.db"),
                          TRADERBRIDGE_LOG_DIR=str(root / "logs"),
                          TRADERBRIDGE_DAILY_ARCHIVE="0", TRADERBRIDGE_TODAY_WARMUP="0")
        with redirect_stdout(io.StringIO()), ExitStack() as resources:
            resources.callback(logging.shutdown)
            result = worker(case, repeat, root, resources)
        print(json.dumps(result, allow_nan=False))


def summarize(files):
    """Write comparable per-case measurements to stdout for a report or a spreadsheet."""
    table = csv.writer(sys.stdout, lineterminator="\n")
    table.writerow(["case", "runs", "median_ms", "p95_ms", "mean_cpu_ms", "start_mib",
                    "setup_peak_mib", "peak_mib", "child_peak_mib", "communicate_ms",
                    "indicators_ms", "prepare_ms", "replay_ms", "check"])
    seen = set()
    grids = {}
    for path in files:
        with path.open(encoding="utf8") as stream:
            for line in stream:
                record = json.loads(line)
                if "case" not in record:
                    continue
                name, samples = record["case"], record["samples"]
                if name in seen:
                    raise ValueError(f"Duplicate case: {name}")
                seen.add(name)
                if name.startswith(("python-", "rust-")):
                    size = name.split("-")[1]
                    if grids.setdefault(size, record["check"]) != record["check"]:
                        raise ValueError(f"Grid mismatch at {size}")
                times = sorted(s["ms"] for s in samples)
                n = len(times)
                parts = samples[0].get("parts_ms", {})
                table.writerow([name, n, round(median(times), 4),
                                times[math.ceil(.95*n)-1] if n >= 20 else "",
                                round(sum(s["cpu_ms"] for s in samples)/n, 3),
                                record["start_mib"], record["setup_peak_mib"],
                                max(s["peak_mib"] for s in samples),
                                max(s.get("child_peak_mib", 0) for s in samples) or "",
                                median(s.get("ipc_ms", 0) for s in samples) or "",
                                *(median(s["parts_ms"][key] for s in samples) if key in parts else ""
                                  for key in ("indicators", "prepare", "replay")),
                                json.dumps(record["check"], separators=(",", ":"))])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--summarize", nargs="+", type=Path, metavar="JSONL")
    parser.add_argument("--repeat", type=int)
    parser.add_argument("--out", type=Path, default=Path("reports/project.jsonl"))
    args = parser.parse_args()
    if args.summarize:
        summarize(args.summarize)
        return
    if args.repeat is not None and args.repeat < 1:
        parser.error("repeat must be positive")
    if args.worker:
        isolate(args.worker, args.repeat or 1)
        return
    from tests.project_workloads import CASES
    cases = args.cases or list(CASES)
    if set(cases) - CASES.keys():
        parser.error(f"Unknown cases: {set(cases) - CASES.keys()}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    grids = {}
    with args.out.open("x", encoding="utf8") as out:
        print(json.dumps(dict(python=platform.python_version(), os=platform.platform(),
                              cpus=os.cpu_count())), file=out, flush=True)
        for case in cases:
            command = [sys.executable, "-m", "tests.benchmark_project", "--worker", case,
                       "--repeat", str(args.repeat or CASES[case])]
            row = json.loads(subprocess.check_output(command))
            if case.startswith(("python-", "rust-")):
                size = case.split("-")[1]
                if grids.setdefault(size, row["check"]) != row["check"]:
                    raise AssertionError(f"Grid results differ at {size} bars")
            print(json.dumps(row), file=out, flush=True)
            times = [s["ms"] for s in row["samples"]]
            p95 = sorted(times)[math.ceil(.95 * len(times)) - 1] if len(times) >= 20 else None
            print(case, len(times), "median", round(median(times), 3), "p95", p95,
                  "peak MiB", row["samples"][-1]["peak_mib"], flush=True)


if __name__ == "__main__":
    main()
