"""Immutable evidence revisions, isolated from trading state and other research tables."""
from contextlib import closing
import json
import sqlite3


class RevisionConflict(Exception):
    pass


def _decode(row):
    return dict(json.loads(row["payload"]), id=row["id"], version=row["version"],
                recorded_at=row["recorded_at"])


def read(path, cutoff, record_id=None):
    """Apply the knowledge cutoff before choosing the latest revision of each record."""
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return read_snapshot(db, cutoff, record_id)


def read_snapshot(db, cutoff, record_id=None):
    """Use an existing read transaction when coordinating multiple research tables."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_evidence'").fetchone():
        return []
    visible = """SELECT * FROM research_evidence
                 WHERE published_at<=:at AND acquired_at<=:at AND recorded_at<=:at"""
    if record_id:
        query = visible + " AND id=:id ORDER BY version DESC"
    else:
        query = f"""WITH visible AS ({visible})
                    SELECT v.* FROM visible v JOIN
                    (SELECT id, max(version) version FROM visible GROUP BY id) AS latest
                    USING(id,version) ORDER BY recorded_at DESC,id"""
    return [_decode(row) for row in db.execute(query, {"at": cutoff, "id": record_id})]


def append(path, record_id, previous, item, clock):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS research_evidence (
            id TEXT NOT NULL, version INTEGER NOT NULL, published_at TEXT NOT NULL,
            acquired_at TEXT NOT NULL, recorded_at TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (id,version))""")
        latest = db.execute("""SELECT version,recorded_at,payload FROM research_evidence
                               WHERE id=? ORDER BY version DESC LIMIT 1""", (record_id,)).fetchone()
        now = clock()
        if (latest[0] if latest else 0) != previous or (latest and (
                latest[1] > now or json.loads(latest[2])["asset_id"] != item["asset_id"])):
            raise RevisionConflict
        if item["acquired_at"] > now:
            raise RevisionConflict
        db.execute("INSERT INTO research_evidence VALUES (?,?,?,?,?,?)",
                   (record_id, previous+1, item["published_at"], item["acquired_at"],
                    now, json.dumps(item, ensure_ascii=False)))
        return dict(id=record_id, version=previous+1, recorded_at=now)


def visible_revisions(db, cutoff, record_ids):
    """Read only the selected evidence histories within the caller's snapshot."""
    ids = sorted(set(record_ids))
    for offset in range(0, len(ids), 500):
        batch = ids[offset:offset + 500]
        placeholders = ",".join("?" for _ in batch)
        for row in db.execute(f"""SELECT * FROM research_evidence WHERE id IN ({placeholders})
                AND published_at<=? AND acquired_at<=? AND recorded_at<=? ORDER BY id,version""",
                              (*batch, cutoff, cutoff, cutoff)):
            yield _decode(row)


def notice_revisions(path, cutoff):
    """Read all visible revisions in one snapshot without retaining evidence text."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_evidence'").fetchone():
            return
        rows = db.execute("""SELECT id,version,recorded_at,payload FROM research_evidence
                             WHERE published_at<=? AND acquired_at<=? AND recorded_at<=?
                             ORDER BY id,version""", (cutoff, cutoff, cutoff))
        for row in rows:
            yield _decode(row)
