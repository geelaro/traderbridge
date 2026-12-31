"""Append-only private research records in the local research database."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3


def _stamp(value):
    moment = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if moment.tzinfo is None:
        raise ValueError("回放时间必须包含时区")
    return moment.astimezone(timezone(timedelta(hours=8))).isoformat(timespec="microseconds")


class Conflict(Exception):
    pass


def read(path, cutoff, latest_for=None):
    # Compare one canonical timestamp format even for whole-second replay requests.
    cutoff = _stamp(cutoff)
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='strategy_studies'").fetchone():
            return []
        query = "SELECT id,version,recorded_at,reason,payload FROM strategy_studies WHERE recorded_at<=?"
        if latest_for is None:
            rows = db.execute(query + " ORDER BY recorded_at DESC,version DESC,id", (cutoff,))
        else:
            # append() enforces nondecreasing timestamps. Walk the (id,version) key backwards.
            rows = db.execute(query + " AND id=? ORDER BY version DESC LIMIT 1", (cutoff, latest_for))
        return [dict(id=k, version=v, recorded_at=t, reason=why, item=json.loads(payload))
                for k, v, t, why, payload in rows]


def append(path, key, previous, item, reason, clock):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS strategy_studies (
            id TEXT NOT NULL, version INTEGER NOT NULL, recorded_at TEXT NOT NULL,
            reason TEXT, payload TEXT NOT NULL, PRIMARY KEY(id,version))""")
        last = db.execute("SELECT version,recorded_at FROM strategy_studies WHERE id=? ORDER BY version DESC LIMIT 1",
                          (key,)).fetchone()
        now = _stamp(clock())
        if previous != (last[0] if last else 0) or (last and last[1] > now) or item.get("acquired_at", "") > now:
            raise Conflict
        if item["kind"] == "event":
            parent = db.execute("SELECT recorded_at FROM strategy_studies WHERE id=? AND version=?",
                                (item["strategy"], item["strategy_version"])).fetchone()
            if not parent or parent[0] > now:
                raise Conflict
        db.execute("INSERT INTO strategy_studies VALUES (?,?,?,?,?)",
                   (key, previous+1, now, reason, json.dumps(item, ensure_ascii=False)))
        return dict(id=key, version=previous+1, recorded_at=now)
