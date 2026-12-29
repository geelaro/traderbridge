"""Inspect local briefing attempts. No scheduler, delivery adapter or receipt writes."""
import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data.briefings import audit_due, audit_delivery_day, audit_delivery_range, compare_delivery, delivery_status
from scripts.briefing_target import add_target_options, resolve_target


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读查询简报投递记录，默认跨日列出回执未明的时段")
    parser.add_argument("db", type=Path, help="已保存简报的研究库")
    add_target_options(parser)
    parser.add_argument("--day", type=date.fromisoformat, help="列出新加坡业务日 YYYY-MM-DD 的全部已保存时段")
    parser.add_argument("--history", action="store_true", help="附上所列时段历次尝试的状态和时间")
    parser.add_argument("--compare-restored", type=Path, help="只读比对恢复副本中该目标的全部投递记录")
    parser.add_argument("--audit-day", type=date.fromisoformat, help="核对同一目标晨报和午报的本地送达记录 YYYY-MM-DD")
    parser.add_argument("--audit-range", type=date.fromisoformat, nargs=2, metavar=("START", "END"),
                        help="逐日核对新加坡日期区间内晨报与午报，含首尾两日，最多 366 天")
    parser.add_argument("--due", action="store_true", help="只核对新加坡当地今天已到点的晨午报")
    args = parser.parse_args(argv)
    if args.due and (args.audit_range or args.audit_day or args.history or args.day or args.compare_restored):
        parser.error("--due 不能与其他查询模式合用")
    args.destination = resolve_target(parser, args)
    if args.audit_range and (args.audit_day or args.history or args.day or args.compare_restored):
        parser.error("--audit-range 不能与其他查询模式合用")
    if args.audit_day and (args.history or args.day or args.compare_restored):
        parser.error("--audit-day 不能与其他查询模式合用")
    if args.compare_restored and (args.history or args.day):
        parser.error("比对覆盖全部投递时段，不能与 --day 或 --history 合用")
    day = args.day.isoformat() if args.day else None
    try:
        if args.due:
            report = audit_due(args.db.resolve(), args.destination, datetime.now(timezone.utc))
            print(json.dumps(report, ensure_ascii=False))
            return int(bool(report["issues"]))
        if args.audit_range:
            report = audit_delivery_range(args.db.resolve(), args.destination, *args.audit_range)
            print(json.dumps(report, ensure_ascii=False))
            return 1 if report["flagged_days"] else 0
        if args.audit_day:
            report = audit_delivery_day(args.db.resolve(), args.destination, args.audit_day.isoformat())
            print(json.dumps(report, ensure_ascii=False))
            return 1 if report["issues"] else 0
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
