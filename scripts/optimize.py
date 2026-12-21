"""Preview walk-forward parameter updates, optionally applying them to the watchlist."""

import argparse
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.bootstrap import setup_runtime
setup_runtime()

import tomlkit

from engine.optimize import walk_forward
from utils import get_logger
from utils.env import atomic_write_toml

logger = get_logger("optimize")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("watchlist.toml"))
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--opt-threshold", type=float, default=0.3)
    parser.add_argument("--daily-backend", choices=["python", "rust"], default="python",
                        help="Search backend for daily_macd_kdj only")
    parser.add_argument("--apply", action="store_true", help="Write proposed changes to the configuration")
    args = parser.parse_args(argv)
    if not 0 <= args.opt_threshold <= 1:
        parser.error("--opt-threshold must be between 0 and 1")
    if args.daily_backend == "rust":
        from engine.daily_grid import require_binary
        require_binary()
    os.chdir(ROOT)
    original = args.config.read_bytes()
    config = tomlkit.parse(original.decode("utf-8"))
    updates = {}
    for item in config.get("watchlist", []):
        active = item.get("active")
        if not isinstance(active, str) or not active or active == "enhanced_macd":
            continue
        sym = item["symbol"]
        print(f"滚动优化: {active} @ {sym}")
        try:
            backend = args.daily_backend if active == "daily_macd_kdj" else "python"
            result = walk_forward(active, sym, end=args.date.isoformat(), metric="sharpe",
                                  backend=backend)
        except Exception as exc:
            logger.warning("优化失败 %s/%s: %s", active, sym, exc)
            continue
        windows = result.get("windows", [])
        if not windows:
            continue
        avg = sum(w["test_sharpe"] for w in windows) / len(windows)
        last = windows[-1]["test_sharpe"]
        params = windows[-1].get("best_params")
        if not params or avg <= 0 or last >= avg * (1 - args.opt_threshold):
            continue
        current = config.get("strategy", {}).get(active, {})
        if all(current.get(k) == v for k, v in params.items()):
            continue
        print(f"{sym} {active} 样本外 Sharpe 均值 {avg:.2f}，最近 {last:.2f}，建议 {params}")
        if active in updates and updates[active] != params:
            updates[active] = None
        else:
            updates[active] = params

    for active, params in updates.items():
        if params is None:
            print(f"{active} 在不同标的间的建议冲突，跳过共享参数更新")
        elif args.apply:
            if "strategy" not in config:
                config.add("strategy", tomlkit.table())
            if active not in config["strategy"]:
                config["strategy"].add(active, tomlkit.table())
            config["strategy"][active].update(params)
    if args.apply and any(updates.values()):
        if args.config.read_bytes() != original:
            raise SystemExit("优化期间配置已变化，未写入")
        atomic_write_toml(args.config, tomlkit.dumps(config))
        print(f"已更新 {args.config}")
    elif not args.apply:
        print("仅预览，未写入配置。使用 --apply 可应用无冲突的建议。")


if __name__ == "__main__":
    main()
