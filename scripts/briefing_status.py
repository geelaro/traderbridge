"""Inspect local briefing attempts. No scheduler, delivery adapter or receipt writes."""
import argparse
from datetime import date
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data.briefings import compare_delivery, delivery_status


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读查询简报投递记录，默认跨日列出回执未明的时段")
    parser.add_argument("db", type=Path, help="已保存简报的研究库")
    parser.add_argument("--destination", required=True, help="单个投递目标的本地代号")
    parser.add_argument("--day", type=date.fromisoformat, help="列出新加坡业务日 YYYY-MM-DD 的全部已保存时段")
    parser.add_argument("--history", action="store_true", help="附上所列时段历次尝试的状态和时间")
    parser.add_argument("--compare-restored", type=Path, help="只读比对恢复副本中该目标的全部投递记录")
    args = parser.parse_args(argv)
    if args.compare_restored and (args.history or args.day):
        parser.error("比对覆盖全部投递时段，不能与 --day 或 --history 合用")
    day = args.day.isoformat() if args.day else None
    try:
        if args.compare_restored:
            report = compare_delivery(args.db.resolve(), args.compare_restored.resolve(), args.destination)
            print(json.dumps(report, ensure_ascii=False))
            return 1 if report["issues"] or not report["checked"] else 0
        rows = delivery_status(args.db.resolve(), args.destination, day=day, history=args.history)
    except (OSError, sqlite3.Error):
        parser.error("无法读取简报记录，请核对研究库路径、权限及表结构")
    except ValueError as exc:
        parser.error(str(exc))
    unknown = sum(row["status"] == "unknown" for row in rows)
    print(json.dumps(dict(day=day, unknown=unknown, rows=rows), ensure_ascii=False))
    return 1 if unknown else 0


if __name__ == "__main__":
    sys.exit(main())
