"""Read selected closing marks from the existing cache without creating or refreshing it."""
from contextlib import closing
from decimal import Decimal, InvalidOperation
import sqlite3


def marks(path, symbol, benchmark, dates):
    return marks_for_symbols(path, (symbol, benchmark), dates)


def marks_for_symbols(path, symbols, dates):
    """Read all requested prices and FX rates from one SQLite snapshot."""
    if not dates:
        return {}
    result = {}
    for key, day, close, source in _closing_rows(path, symbols, min(dates), max(dates)):
        if day not in dates or close is None:
            continue
        try:
            price = Decimal(str(close)).quantize(Decimal("0.000001"))
            if price.is_finite() and 0 < price <= 10**12:
                result[key, day] = dict(close=str(price), source=source or "来源未记录")
        except InvalidOperation:
            continue
    return result


def latest_fund_closes(path, symbols, first, last):
    """Fund assets check positivity before rounding, unlike research marks."""
    result = {}
    for key, day, close, _ in _closing_rows(path, symbols, first, last, with_source=False):
        if close is None or (key in result and day <= result[key][0]):
            continue
        price = Decimal(str(close))
        if price.is_finite() and price > 0:
            result[key] = (day, format(price, ".6f"))
    return result


def _closing_rows(path, symbols, first, last, *, with_source=True):
    keys = list(dict.fromkeys(symbols))
    if not keys or not path.exists():
        return
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ohlcv_daily'").fetchone():
            return
        # Older funds caches can lack the source column. Reads must not migrate them.
        source = "source" if with_source else "NULL"
        # Leave room for both date parameters on SQLite builds limited to 999 variables.
        for start in range(0, len(keys), 500):
            batch = keys[start:start + 500]
            params = ",".join("?" for _ in batch)
            sql = f"""SELECT symbol,date,close,{source} FROM ohlcv_daily
                      WHERE symbol IN ({params}) AND date BETWEEN ? AND ?"""
            yield from db.execute(sql, (*batch, first, last))
