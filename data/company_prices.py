"""Read selected closing marks from the existing cache without creating or refreshing it."""
from contextlib import closing
from decimal import Decimal, InvalidOperation
import sqlite3


def marks(path, symbol, benchmark, dates):
    return marks_for_symbols(path, (symbol, benchmark), dates)


def marks_for_symbols(path, symbols, dates):
    """Read all requested prices and FX rates from one SQLite snapshot."""
    keys = list(dict.fromkeys(symbols))
    if not keys or not dates or not path.exists():
        return {}
    first, last = min(dates), max(dates)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ohlcv_daily'").fetchone():
            return {}
        result = {}
        # Leave room for both date parameters on SQLite builds limited to 999 variables.
        for start in range(0, len(keys), 500):
            batch = keys[start:start + 500]
            params = ",".join("?" for _ in batch)
            sql = f"""SELECT symbol,date,close,source FROM ohlcv_daily
                      WHERE symbol IN ({params}) AND date BETWEEN ? AND ?"""
            for key, day, close, source in db.execute(sql, (*batch, first, last)):
                if day not in dates or close is None:
                    continue
                try:
                    price = Decimal(str(close)).quantize(Decimal("0.000001"))
                    if price.is_finite() and 0 < price <= 10**12:
                        result[key, day] = dict(close=str(price), source=source or "来源未记录")
                except InvalidOperation:
                    continue
        return result
