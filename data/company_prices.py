"""Read selected US closing marks from the existing cache without creating or refreshing it."""
from contextlib import closing
from decimal import Decimal, InvalidOperation
import sqlite3


def marks(path, symbol, benchmark, dates):
    if not dates or not path.exists():
        return {}
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ohlcv_daily'").fetchone():
            return {}
        sql = """SELECT symbol,date,close,source FROM ohlcv_daily
                 WHERE symbol IN (?,?) AND date BETWEEN ? AND ?"""
        result = {}
        for key, day, close, source in db.execute(sql, (symbol, benchmark, min(dates), max(dates))):
            if day not in dates or close is None:
                continue
            try:
                price = Decimal(str(close)).quantize(Decimal("0.000001"))
                if price.is_finite() and 0 < price <= 10**12:
                    result[key, day] = dict(close=str(price), source=source or "来源未记录")
            except InvalidOperation:
                continue
        return result
