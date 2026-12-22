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


def _check_destination(destination):
    if not isinstance(destination, str) or not destination.isprintable() or not destination.strip() or (
            destination != destination.strip()):
        raise ValueError("缺少有效的投递目标标识")


def _delivery_state(recent, version):
    if recent is None:
        return "not_attempted"
    if recent["result"] is None:
        return "unknown"
    if recent["version"] != version:
        return "not_attempted"
    return recent["result"]


def _attempt_info(row):
    return dict(attempt=row["id"], version=row["version"], result=row["result"] or "unknown",
                started_at_utc=row["started_at"], resolved_at_utc=row["resolved_at"])


def delivery_status(path, destination, *, day=None, history=False):
    """Inspect one target in a single read snapshot. Without a day, list unresolved slots only."""
    _check_destination(destination)
    with _transaction(path) as db:
        if db is None:
            raise ValueError("找不到已保存简报的研究库")
        has_attempts = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='briefing_attempts'").fetchone()
        slots = {}
        if day is not None:
            for row in db.execute("""SELECT slot,max(version) FROM research_briefings
                                     WHERE day=? GROUP BY slot""", (day,)):
                slots[day, row[0]] = row[1]
        if has_attempts:
            for row in db.execute("""SELECT a.day,a.slot,max(b.version)
                FROM briefing_attempts a LEFT JOIN research_briefings b ON a.day=b.day AND a.slot=b.slot
                WHERE a.destination=? AND ((? IS NULL AND a.result IS NULL) OR a.day=?)
                GROUP BY a.day,a.slot""", (destination, day, day)):
                slots[row[0], row[1]] = row[2]
        reports = []
        for (date, slot), version in sorted(slots.items()):
            recent, attempts = None, []
            if has_attempts:
                for row in db.execute("""SELECT a.id,a.version,a.started_at,a.result,a.resolved_at,
                        a.evidence IS NOT NULL AS has_evidence,b.version AS saved
                    FROM briefing_attempts a LEFT JOIN research_briefings b
                    ON a.day=b.day AND a.slot=b.slot AND a.version=b.version
                    WHERE a.day=? AND a.slot=? AND a.destination=? ORDER BY a.id""", (date, slot, destination)):
                    resolved = row["result"] is not None
                    if (row["saved"] is None or resolved != bool(row["has_evidence"])
                            or resolved != (row["resolved_at"] is not None)
                            or (recent and recent["result"] is None)):
                        raise ValueError("简报版本或投递回执记录不一致，请人工核对")
                    recent = row
                    if history:
                        attempts.append(_attempt_info(row))
            report = dict(day=date, slot=slot, current_version=version, status=_delivery_state(recent, version),
                          latest_attempt=_attempt_info(recent) if recent else None)
            if history:
                report["attempts"] = attempts
            reports.append(report)
        return reports


def reserve_delivery(path, day, slot, version, destination):
    """Offline delivery rehearsal only. Reserve once before any potential handoff.

    An unfinished attempt stays unknown after restart. Only explicit proof of
    non-delivery allows another attempt. No scheduler or sender calls this.
    """
    _check_destination(destination)
    if not path.exists():
        raise ValueError("未生成该版本简报")
    with _transaction(path, write=True) as db:
        current = db.execute("SELECT max(version) FROM research_briefings WHERE day=? AND slot=?",
                             (day, slot)).fetchone()[0]
        if current is None or current != version:
            raise ValueError("只能核对当前已保存的简报版本")
        db.execute("""CREATE TABLE IF NOT EXISTS briefing_attempts (
            id INTEGER PRIMARY KEY, day TEXT NOT NULL, slot TEXT NOT NULL, version INTEGER NOT NULL,
            destination TEXT NOT NULL, started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            result TEXT CHECK(result IN ('delivered','not_delivered')),
            evidence TEXT, resolved_at TEXT,
            FOREIGN KEY(day,slot,version) REFERENCES research_briefings(day,slot,version))""")
        db.execute("""CREATE INDEX IF NOT EXISTS briefing_target
                   ON briefing_attempts(day,slot,destination,id)""")
        # A correction cannot bypass an unknown receipt for the same time slot.
        recent = db.execute("""SELECT * FROM briefing_attempts
            WHERE day=? AND slot=? AND destination=? ORDER BY id DESC LIMIT 1""",
            (day, slot, destination)).fetchone()
        if _delivery_state(recent, version) in ("unknown", "delivered"):
            return dict(attempt=recent["id"], version=recent["version"],
                        status=recent["result"] or "unknown", reserved=False)
        key = db.execute("""INSERT INTO briefing_attempts(day,slot,version,destination)
            VALUES (?,?,?,?)""", (day, slot, version, destination)).lastrowid
        return dict(attempt=key, version=version, status="unknown", reserved=True)


def resolve_delivery(path, attempt, result, evidence):
    """Record a verified receipt reference, never infer success from content generation."""
    if result not in ("delivered", "not_delivered") or not evidence.strip() or evidence.strip() != evidence:
        raise ValueError("须核实是否送达并提供回执依据")
    if not path.exists():
        raise ValueError("没有该次投递记录")
    with _transaction(path, write=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='briefing_attempts'").fetchone():
            raise ValueError("没有该次投递记录")
        row = db.execute("SELECT * FROM briefing_attempts WHERE id=?", (attempt,)).fetchone()
        if row is None:
            raise ValueError("没有该次投递记录")
        if row["result"] is not None:
            if row["result"] != result or row["evidence"] != evidence:
                raise ValueError("回执与已核实结果冲突")
            return False
        if db.execute("SELECT 1 FROM briefing_attempts WHERE destination=? AND evidence=?",
                      (row["destination"], evidence)).fetchone():
            raise ValueError("该回执已经关联另一投递记录")
        db.execute("""UPDATE briefing_attempts SET result=?,evidence=?,resolved_at=CURRENT_TIMESTAMP
                   WHERE id=?""", (result, evidence, attempt))
        return True
