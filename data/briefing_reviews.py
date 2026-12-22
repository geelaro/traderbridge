"""Append-only manual checks bound to a specific imported briefing."""
from contextlib import closing, contextmanager
import json
import sqlite3


@contextmanager
def transaction(path, *, write=False):
    if not path.exists():
        yield None
        return
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(path.as_uri()+"?mode="+mode, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def _exists(db, name):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def edition(db, day, slot, version):
    if _exists(db, "research_briefings"):
        row = db.execute("""SELECT * FROM research_briefings
                            WHERE day=? AND slot=? AND version=?""", (day, slot, version)).fetchone()
        if row:
            return dict(row)
    return None


def review(db, edition, number=None, *, cutoff=None):
    if not edition or not _exists(db, "briefing_reviews"):
        return None
    row = db.execute("""SELECT * FROM briefing_reviews WHERE day=? AND slot=? AND version=?
                      AND (? IS NULL OR revision=?) AND (? IS NULL OR saved_at<=?)
                      ORDER BY revision DESC LIMIT 1""",
                     (edition["day"], edition["slot"], edition["version"], number, number, cutoff, cutoff)).fetchone()
    if row:
        return dict(revision=row["revision"], saved_at=row["saved_at"], **json.loads(row["payload"]))
    return None


def append(db, edition, revision, saved_at, payload):
    db.execute("""CREATE TABLE IF NOT EXISTS briefing_reviews (
        day TEXT NOT NULL, slot TEXT NOT NULL, version INTEGER NOT NULL,
        revision INTEGER NOT NULL, saved_at TEXT NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY(day,slot,version,revision),
        FOREIGN KEY(day,slot,version) REFERENCES research_briefings(day,slot,version)
    )""")
    db.execute("INSERT INTO briefing_reviews VALUES (?,?,?,?,?,?)",
               (edition["day"], edition["slot"], edition["version"], revision, saved_at,
                json.dumps(payload, ensure_ascii=False)))
