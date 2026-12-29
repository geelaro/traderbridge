"""Append-only research reviews. No account ledger or order writes."""
from contextlib import closing
import hashlib
import json
import sqlite3


def read(path, decision):
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='continuous_reviews'").fetchone():
            return []
        return [dict(id=k, recorded_at=t, report=json.loads(payload)) for k,t,payload in db.execute(
            "SELECT id,recorded_at,payload FROM continuous_reviews WHERE decision=? ORDER BY id DESC", (decision,))]


def append(db, decision, report, stamp):
    payload = json.dumps(report, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    db.execute("""CREATE TABLE IF NOT EXISTS continuous_reviews (
        id INTEGER PRIMARY KEY, decision INTEGER NOT NULL, recorded_at TEXT NOT NULL,
        digest TEXT NOT NULL UNIQUE, payload TEXT NOT NULL)""")
    old = db.execute("SELECT id FROM continuous_reviews WHERE digest=?", (digest,)).fetchone()
    if old:
        return dict(id=old[0], duplicate=True)
    cursor = db.execute("INSERT INTO continuous_reviews(decision,recorded_at,digest,payload) VALUES (?,?,?,?)",
                        (decision, stamp, digest, payload))
    return dict(id=cursor.lastrowid, duplicate=False)
