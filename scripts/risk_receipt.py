"""Inspect the configured app destination or reconcile a daily risk receipt offline."""
import argparse
from datetime import date
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data import risk_delivery
from utils.feishu_channel import archive_alias, configured_target


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读显示应用窗口代号或核对风险回执，不发送消息")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--day", type=date.fromisoformat, help="美股收盘交易日")
    parser.add_argument("--attempt", type=int)
    parser.add_argument("--result", choices=["delivered", "not_delivered"])
    args = parser.parse_args(argv)
    if bool(args.db) != bool(args.day) or (args.attempt is None) != (args.result is None):
        parser.error("数据库与日期、尝试编号与结果须分别成对提供")
    if args.result and (not args.db or args.attempt <= 0):
        parser.error("登记回执须指定数据库、日期及正整数尝试编号")
    try:
        _, target, _, _ = configured_target(ROOT, "app", address_only=True)
        destination = archive_alias(target)
        if not args.db:
            print(destination)
            return 0
        path, day = args.db.resolve(), args.day.isoformat()
        if args.result:
            if sys.stdin.isatty():
                print("请输入已核实的回执依据编号", file=sys.stderr)
            evidence = sys.stdin.readline(1026).rstrip("\r\n")
            if len(evidence) > 1024 or (not sys.stdin.isatty() and sys.stdin.read(1)):
                parser.error("仅接受一行回执编号，最长 1024 个字符")
            risk_delivery.resolve(path, destination, day, args.attempt, args.result, evidence)
        print(json.dumps(dict(destination=destination, day=day,
                              latest=risk_delivery.status(path, destination, day))))
        return 0
    except (OSError, ValueError, sqlite3.Error):
        parser.error("请核实应用窗口、数据库、交易日、尝试编号与回执依据")


if __name__ == "__main__":
    sys.exit(main())
