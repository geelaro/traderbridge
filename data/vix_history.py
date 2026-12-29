"""Independent Cboe observations. A fetch time is never backdated to the session."""
from contextlib import closing
from decimal import Decimal
import sqlite3


def archive_path(cache):
    return cache.with_name(cache.name + ".vix.db")


def append(cache, rows, observed):
    with closing(sqlite3.connect(archive_path(cache))) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS observations(
            day TEXT, close TEXT NOT NULL, observed TEXT, PRIMARY KEY(day,observed))""")
        for day, value in rows:
            price = Decimal(str(value))
            if not price.is_finite() or price <= 0 or price != price.quantize(Decimal(".000001")):
                raise ValueError("无效 VIX 收盘价")
            db.execute("""INSERT INTO observations SELECT ?,?,? WHERE
                (SELECT close FROM observations WHERE day=? ORDER BY observed DESC LIMIT 1) IS NOT ?""",
                       (day, format(price, ".6f"), observed, day, format(price, ".6f")))
        return db.total_changes


def read(cache, first, last, observed):
    path = archive_path(cache)
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        return {d: dict(close=v, source="Cboe", available=t) for d, v, t in db.execute(
            """SELECT day,close,observed FROM observations WHERE day BETWEEN ? AND ?
               AND observed<=? ORDER BY observed""", (first, last, observed))}
