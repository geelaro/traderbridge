"""Append-only research snapshots keyed by instrument and investment horizon."""
from contextlib import closing
import json
import sqlite3


class Conflict(Exception):
    pass


def history(path, cutoff, *, latest_for=None):
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='opportunities'").fetchone():
            return []
        query = "SELECT payload,version,recorded_at FROM opportunities WHERE recorded_at<=?"
        params = (cutoff,)
        if latest_for is not None:
            # Apply the cutoff before selecting the latest revision.
            query += " AND asset_id=? AND horizon=?"
            params += latest_for
        query += " ORDER BY recorded_at DESC,version DESC"
        if latest_for is not None:
            query += " LIMIT 1"
        return [dict(json.loads(payload), version=version, recorded_at=stamp)
                for payload, version, stamp in db.execute(query, params)]


def append(path, snapshot, clock):
    item = snapshot["item"]
    key = item["asset_id"], item["horizon"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS opportunities (
            asset_id TEXT NOT NULL, horizon TEXT NOT NULL, version INTEGER NOT NULL,
            recorded_at TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(asset_id,horizon,version))""")
        latest = db.execute("""SELECT version,recorded_at FROM opportunities WHERE asset_id=? AND horizon=?
                               ORDER BY version DESC LIMIT 1""", key).fetchone()
        stamp = clock()
        if (latest[0] if latest else 0) != item["previous"] or (latest and latest[1] > stamp):
            raise Conflict
        version = item["previous"] + 1
        db.execute("INSERT INTO opportunities VALUES (?,?,?,?,?)",
                   (*key, version, stamp, json.dumps(snapshot, ensure_ascii=False)))
        return dict(version=version, recorded_at=stamp)


def focus_snapshot(path, cutoff):
    """Read visible evidence and latest opportunities from one research snapshot."""
    from data import research_evidence

    if not path.exists():
        return [], []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        evidence = research_evidence.read_snapshot(db, cutoff)
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='opportunities'").fetchone():
            return evidence, []
        rows = db.execute("""
            SELECT payload FROM opportunities JOIN (
                SELECT asset_id, horizon, MAX(version) AS version FROM opportunities
                WHERE recorded_at <= ? GROUP BY asset_id, horizon
            ) USING (asset_id, horizon, version)
            ORDER BY recorded_at DESC, asset_id, horizon
        """, (cutoff,))
        return evidence, [json.loads(row["payload"])["item"] for row in rows]
