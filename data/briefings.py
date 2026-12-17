"""Append-only Singapore briefing editions in the local research database."""
from contextlib import closing, contextmanager
import sqlite3


class PreviewChanged(Exception):
    pass


@contextmanager
def _transaction(path, *, write=False):
    if not write and not path.exists():
        yield None
        return
    mode = "rwc" if write else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if write:
            db.execute("""CREATE TABLE IF NOT EXISTS research_briefings (
                day TEXT NOT NULL, slot TEXT NOT NULL CHECK(slot IN ('08:00','14:00')),
                version INTEGER NOT NULL, digest TEXT NOT NULL, source TEXT NOT NULL,
                event_at TEXT NOT NULL, acquired_at TEXT NOT NULL, content TEXT NOT NULL,
                baseline INTEGER, imported_at TEXT NOT NULL,
                PRIMARY KEY(day,slot,version), UNIQUE(day,slot,digest)
            )""")
        elif not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_briefings'").fetchone():
            yield None
            return
        yield db


def history(path, day):
    with _transaction(path) as db:
        if db is None:
            return []
        return [dict(r) for r in db.execute("""
            SELECT day,slot,version,digest,source,event_at,acquired_at,baseline,imported_at
            FROM research_briefings WHERE day=? ORDER BY slot,version DESC
        """, (day,))]


def edition(path, day, slot, version):
    with _transaction(path) as db:
        if db is not None:
            row = db.execute("""SELECT * FROM research_briefings
                                WHERE day=? AND slot=? AND version=?""", (day, slot, version)).fetchone()
            if row:
                return dict(row)
    return None


def _inspect(db, item):
    version, baseline = 1, None
    if db is not None:
        pair = item["day"], item["slot"]
        prior = db.execute("""SELECT version,baseline FROM research_briefings
                              WHERE day=? AND slot=? AND digest=?""", (*pair, item["digest"])).fetchone()
        if prior:
            return dict(duplicate=True, version=prior["version"], baseline=prior["baseline"])
        version = db.execute("""SELECT coalesce(max(version),0)+1 FROM research_briefings
                                WHERE day=? AND slot=?""", pair).fetchone()[0]
        if item["slot"] == "14:00":
            baseline = db.execute("""SELECT version FROM research_briefings
                WHERE day=? AND slot='08:00' AND acquired_at<=?
                ORDER BY acquired_at DESC,version DESC LIMIT 1""",
                (item["day"], item["acquired_at"])).fetchone()
            baseline = baseline[0] if baseline else None
    return dict(duplicate=False, version=version, baseline=baseline)


def inspect_import(path, item):
    with _transaction(path) as db:
        return _inspect(db, item)


def append(path, item, expected, imported_at):
    with _transaction(path, write=True) as db:
        state = _inspect(db, item)
        if state["duplicate"]:
            return state
        if state != expected:
            raise PreviewChanged
        db.execute("""INSERT INTO research_briefings
            (day,slot,version,digest,source,event_at,acquired_at,content,baseline,imported_at)
            VALUES (:day,:slot,:version,:digest,:source,:event_at,:acquired_at,:content,:baseline,:imported_at)
        """, {**item, **state, "imported_at": imported_at})
        return state
