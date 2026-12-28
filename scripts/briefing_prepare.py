"""Check or reserve a local briefing attempt. Never sends anything."""
import argparse
from datetime import date
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data.briefings import prepare_delivery


def main(argv=None):
    parser = argparse.ArgumentParser(description="预检晨午报，默认只读，不投递消息")
    parser.add_argument("db", type=Path)
    parser.add_argument("--day", required=True, type=date.fromisoformat)
    parser.add_argument("--slot", required=True, choices=["08:00", "14:00"])
    parser.add_argument("--version", required=True, type=int)
    parser.add_argument("--destination", required=True)
    parser.add_argument("--reserve", action="store_true", help="仅登记本地尝试，未核实前保持 unknown")
    args = parser.parse_args(argv)
    try:
        result = prepare_delivery(args.db.resolve(), args.day.isoformat(), args.slot,
                                  args.version, args.destination, reserve=args.reserve)
    except (sqlite3.Error, OSError, TypeError, OverflowError, UnicodeError):
        parser.error("无法核实简报库，请检查路径、结构及权限")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result))
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
