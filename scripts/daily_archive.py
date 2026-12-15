"""Manually archive one completed session. The API owns the daily schedule."""

import argparse
import os
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.bootstrap import setup_runtime
setup_runtime()

import exchange_calendars as xcals

from api.archive_scheduler import BEIJING, due_slot, run
from utils.market_calendar import latest_close


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, help="补录已收盘的美股交易日")
    parser.add_argument("--replace", action="store_true", help="配合 --date 重建指定日期的归档")
    args = parser.parse_args()
    if args.replace and not args.date:
        parser.error("--replace 必须指定 --date")
    now = datetime.now(BEIJING)
    day = args.date or latest_close(due_slot(now))
    if day > latest_close(now) or not xcals.get_calendar("XNYS").is_session(day.isoformat()):
        parser.error("日期必须是已收盘的美股交易日")
    run(day, replace=args.replace)


if __name__ == "__main__":
    main()
