"""Record a manually verified local briefing receipt. Never sends or retries."""
import argparse
from datetime import date
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data.briefings import DeliveryTarget, resolve_delivery
from scripts.briefing_target import add_target_options, resolve_target


def main(argv=None):
    parser = argparse.ArgumentParser(description="登记已人工核实的简报回执，标准输入提供一行回执编号，不发送消息")
    parser.add_argument("db", type=Path, help="已有投递尝试的研究库")
    add_target_options(parser)
    parser.add_argument("--day", type=date.fromisoformat, required=True, help="新加坡业务日 YYYY-MM-DD")
    parser.add_argument("--slot", choices=["08:00", "14:00"], required=True)
    parser.add_argument("--version", type=int, required=True, help="该次尝试对应的简报版本")
    parser.add_argument("--attempt", type=int, required=True, help="已核实的投递尝试编号")
    parser.add_argument("--result", required=True, choices=["delivered", "not_delivered"])
    args = parser.parse_args(argv)
    args.destination = resolve_target(parser, args)
    if args.attempt <= 0 or args.version <= 0:
        parser.error("尝试编号及版本必须为正整数")
    target = DeliveryTarget(args.destination, args.day.isoformat(), args.slot, args.version)
    try:
        if sys.stdin.isatty():
            print("请输入已核实的回执编号并按回车", file=sys.stderr)
        evidence = sys.stdin.readline(1026).rstrip("\r\n")
        if len(evidence) > 1024 or (not sys.stdin.isatty() and sys.stdin.read(1)):
            parser.error("仅接受一行回执编号，最长 1024 个字符")
        changed = resolve_delivery(args.db.resolve(), args.attempt, args.result, evidence, expected=target)
    except (OSError, sqlite3.Error, OverflowError, UnicodeError):
        parser.error("无法登记，请核对输入、研究库路径、权限及表结构")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(dict(attempt=args.attempt, version=args.version, result=args.result, changed=changed)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
