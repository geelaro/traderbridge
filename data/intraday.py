"""Versioned manual attribution preferences. Never mutate trade rows or order state."""
import json


def _decode(value):
    pairs = json.loads(value)
    return None if pairs is None else [tuple(row) for row in pairs]


def selections(db, *, symbol=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='manual_intraday'").fetchone():
        return {}
    rows = db.execute("""SELECT symbol, day, version, pairs FROM manual_intraday
                       WHERE id IN (SELECT max(id) FROM manual_intraday
                                    WHERE ? IS NULL OR symbol=? GROUP BY symbol, day)""", (symbol, symbol))
    return {(s, d): (version, _decode(pairs)) for s, d, version, pairs in rows}


def init_intraday(db):
    db.execute("""CREATE TABLE IF NOT EXISTS manual_intraday (
        id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, day TEXT NOT NULL, version INTEGER NOT NULL,
        ledger_revision INTEGER NOT NULL, pairs TEXT NOT NULL,
        saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(symbol,day,version))""")


def append(db, key, version, revision, pairs):
    init_intraday(db)
    db.execute("""INSERT INTO manual_intraday(symbol,day,version,ledger_revision,pairs)
                  VALUES (?,?,?,?,?)""", (*key, version + 1, revision, json.dumps(pairs)))
