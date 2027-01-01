"""Append-only capture audit. No write path into research editions."""
from datetime import datetime
from hashlib import sha256
import json

from data.briefings import SyncConflict, _transaction
from data.briefing_content import content_digest


def _exists(db, table):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def _read(row):
    raw = row["payload"]
    if sha256(raw).hexdigest() != row["file_digest"]:
        raise SyncConflict("archive_mismatch")
    item = json.loads(raw.decode("utf-8"))
    if (content_digest(item["content"]) != row["digest"]
            or any(item[k] != row[k] for k in ("day", "slot", "message_id", "capture_version"))):
        raise SyncConflict("archive_mismatch")
    return item


def inspect(path, raw, save=False, authorize=None):
    item = json.loads(raw.decode("utf-8"))
    day, slot, number = item["day"], item["slot"], item["capture_version"]
    digest = item["content_sha256"]
    file_digest = sha256(raw).hexdigest()
    with _transaction(path, write=save) as db:
        if save:
            authorize()
            db.execute("""CREATE TABLE IF NOT EXISTS briefing_captures (
                day TEXT NOT NULL, slot TEXT NOT NULL, capture_version INTEGER NOT NULL,
                message_id TEXT NOT NULL, digest TEXT NOT NULL, file_digest TEXT NOT NULL,
                original INTEGER NOT NULL, payload BLOB NOT NULL,
                archived_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(day,slot,capture_version))""")
            db.execute("CREATE INDEX IF NOT EXISTS capture_messages ON briefing_captures(message_id)")
        original = None
        last = 0
        state = dict(version=number, digest=digest, baseline=None, mapped=False, duplicate=False)
        if _exists(db, "briefing_captures"):
            rows = db.execute("""SELECT * FROM briefing_captures
                WHERE (day=? AND slot=?) OR message_id=? ORDER BY capture_version""",
                (day, slot, item["message_id"]))
            for row in rows:
                prior = _read(row)
                if (row["day"], row["slot"]) != (day, slot):
                    raise SyncConflict("source_conflict")
                last = row["capture_version"]
                if last == number:
                    if row["file_digest"] != file_digest:
                        raise SyncConflict("source_conflict")
                    return dict(state, mapped=True, duplicate=True)
                same_message = prior["message_id"] == item["message_id"]
                same_version = (item["source_version"] is not None
                                and prior["source_version"] == item["source_version"]
                                and prior["source_id"] == item["source_id"])
                if same_message and (prior["source"] != item["source"]
                                     or prior["published_at"] != item["published_at"]):
                    raise SyncConflict("source_conflict")
                if same_version and (not same_message or prior["raw_sha256"] != item["raw_sha256"]):
                    raise SyncConflict("source_conflict")
                if same_message:
                    if row["digest"] == digest:
                        original = row["original"]
                    elif not (item["source_version"] and prior["source_version"]
                              and item["source_version"] > prior["source_version"]):
                        raise SyncConflict("source_conflict")
        if number != last + 1:
            raise SyncConflict("missing_version")
        if save:
            db.execute("""INSERT INTO briefing_captures
                (day,slot,capture_version,message_id,digest,file_digest,original,payload)
                VALUES (?,?,?,?,?,?,?,?)""",
                (day, slot, number, item["message_id"], digest, file_digest, original or number, raw))
        return dict(state, mapped=save, duplicate=original is not None)


def _matches(item, meta):
    def instant(text):
        return datetime.fromisoformat(text.replace("Z", "+00:00"))

    if any(item[k] not in (None, meta[k]) for k in ("source_id", "source_version")):
        return False
    if instant(item["published_at"]) != instant(meta["published_at"]):
        return False
    if item["event_at"] and instant(item["event_at"]) != instant(meta["event_at"]):
        return False
    baseline = item["baseline"]
    return not baseline or (baseline["source_id"] == meta["baseline_source_id"]
                            and baseline["source_version"] == meta["baseline_source_version"]
                            and meta["baseline_sha256"] in (None, baseline["content_sha256"]))


def history(path, day, *, include_repeats=False):
    with _transaction(path) as db:
        if not _exists(db, "briefing_captures"):
            return []
        links = {}
        if _exists(db, "briefing_sources"):
            for row in db.execute("""SELECT s.*, b.content FROM briefing_sources s
                    JOIN research_briefings b USING(day,slot,version,digest) WHERE s.day=?
                    AND b.baseline IS s.baseline ORDER BY s.source_version""", (day,)):
                meta = json.loads(row["metadata"])
                if content_digest(row["content"]) == row["digest"]:
                    key = row["slot"], meta["source"], meta["message_id"], row["digest"]
                    links.setdefault(key, []).append((meta, row["version"]))
        result = []
        for row in db.execute("""SELECT * FROM briefing_captures WHERE day=? AND (? OR original=capture_version)
                                 ORDER BY slot,capture_version DESC""", (day, include_repeats)):
            item = _read(row)
            key = row["slot"], item["source"], item["message_id"], row["digest"]
            match = next((version for meta, version in links.get(key, [])
                          if _matches(item, meta)), None)
            result.append(dict(item, research_version=match, file_sha256=row["file_digest"]))
        return result
