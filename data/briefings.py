"""Append-only Singapore briefing editions in the local research database."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import sqlite3
import json
from hashlib import sha256

from data.briefing_content import content_digest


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


class SyncConflict(Exception):
    """Safe reason code for the receiver."""


def _mapped(db, source_id, version):
    if db is None or not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='briefing_sources'"
    ).fetchone():
        return None
    row = db.execute("""
        SELECT s.*, b.content, b.digest AS stored, b.baseline AS linked
        FROM briefing_sources s LEFT JOIN research_briefings b USING(day,slot,version)
        WHERE source_id=? AND source_version=?
    """, (source_id, version)).fetchone()
    if row and (row["digest"] != row["stored"] or row["baseline"] != row["linked"]
                or content_digest(row["content"]) != row["digest"]):
        raise SyncConflict("archive_mismatch")
    if row:
        meta = json.loads(row["metadata"])
        if (sha256(json.dumps(meta, sort_keys=True).encode()).hexdigest() != row["fingerprint"]
                or meta["source_id"] != source_id or meta["source_version"] != version
                or meta["day"] != row["day"] or meta["slot"] != row["slot"]
                or meta["content_sha256"] != row["digest"]):
            raise SyncConflict("archive_mismatch")
    return row


def _exact(db, item, state):
    meta = item["sync"]
    key = meta["source_id"], meta["source_version"]
    existing = _mapped(db, *key)
    if existing and existing["fingerprint"] != item["fingerprint"]:
        raise SyncConflict("source_conflict")
    if key[1] > 1:
        previous = _mapped(db, key[0], key[1] - 1)
        if not previous:
            raise SyncConflict("missing_version")
        if (previous["day"], previous["slot"]) != (item["day"], item["slot"]):
            raise SyncConflict("source_conflict")
    baseline = None
    if item["slot"] == "14:00":
        morning = _mapped(db, meta["baseline_source_id"], meta["baseline_source_version"])
        if not morning:
            raise SyncConflict("pending_baseline")
        if (morning["day"] != item["day"] or morning["slot"] != "08:00"
                or meta["baseline_sha256"] not in (None, morning["digest"])):
            raise SyncConflict("source_conflict")
        baseline = morning["version"]
    if state["duplicate"]:
        row = db.execute("SELECT content FROM research_briefings WHERE day=? AND slot=? AND version=?",
                         (item["day"], item["slot"], state["version"])).fetchone()
        if state["baseline"] != baseline or content_digest(row[0]) != item["digest"]:
            raise SyncConflict("source_conflict")
    return dict(state, baseline=baseline, mapped=bool(existing),
                reference=morning["fingerprint"] if baseline is not None else None)


def _record_source(db, item, state, now):
    db.execute("""CREATE TABLE IF NOT EXISTS briefing_sources (
        source_id TEXT, source_version INTEGER, day TEXT, slot TEXT, version INTEGER,
        digest TEXT, baseline INTEGER, fingerprint TEXT, metadata TEXT, mapped_at TEXT,
        PRIMARY KEY(source_id,source_version))""")
    db.execute("""INSERT INTO briefing_sources VALUES
        (:source_id,:source_version,:day,:slot,:version,:digest,:baseline,:fingerprint,:metadata,:now)""",
        {**item, **item["sync"], **state, "metadata": json.dumps(item["sync"]), "now": now})


def _inspect(db, item):
    state = _edition_state(db, item)
    return _exact(db, item, state) if "sync" in item else state


def _edition_state(db, item):
    version, baseline = 1, None
    if db is not None:
        pair = item["day"], item["slot"]
        prior = db.execute("""SELECT version,baseline FROM research_briefings
                              WHERE day=? AND slot=? AND digest=?""", (*pair, item["digest"])).fetchone()
        if prior:
            return dict(duplicate=True, version=prior["version"], baseline=prior["baseline"])
        version = db.execute("""SELECT coalesce(max(version),0)+1 FROM research_briefings
                                WHERE day=? AND slot=?""", pair).fetchone()[0]
        if item["slot"] == "14:00" and "sync" not in item:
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
        if state.get("mapped") or (state["duplicate"] and "sync" not in item):
            return state
        if state != expected:
            raise PreviewChanged
        if "sync" in item:
            _record_source(db, item, state, imported_at)
            if state["duplicate"]:
                return state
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


def _valid_evidence(value):
    return isinstance(value, str) and value.isprintable() and bool(value) and value.strip() == value


def _timestamp(value):
    if not isinstance(value, str) or len(value) != 19:
        return False
    try:
        return datetime.fromisoformat(value).isoformat(" ") == value
    except ValueError:
        return False


def _checked_attempts(db, destination, day=None, slot=None, *, through=None):
    # Count evidence uses across the whole target, before narrowing to one day.
    rows = db.execute("""WITH attempts AS (
        SELECT *,count(*) OVER (PARTITION BY evidence) AS uses
        FROM briefing_attempts WHERE destination=?)
        SELECT a.*,b.version AS saved FROM attempts a LEFT JOIN research_briefings b
        ON a.day=b.day AND a.slot=b.slot AND a.version=b.version
        WHERE (? IS NULL OR a.day BETWEEN ? AND ?) AND (? IS NULL OR a.slot=?)
        ORDER BY a.day,a.slot,a.id""", (destination, day, day, through or day, slot, slot))
    previous = None
    for row in rows:
        result, evidence, resolved = row["result"], row["evidence"], row["resolved_at"]
        if result is None:
            valid = evidence is None and resolved is None
        else:
            valid = (result in ("delivered", "not_delivered") and _valid_evidence(evidence)
                     and row["uses"] == 1 and _timestamp(resolved))
        if (not valid or row["saved"] is None or not _timestamp(row["started_at"])
                or (resolved is not None and resolved < row["started_at"])):
            raise ValueError("简报版本或投递回执记录不一致，请人工核对")
        if previous and (previous["day"], previous["slot"]) == (row["day"], row["slot"]):
            if (previous["result"] is None or previous["resolved_at"] > row["started_at"]
                    or previous["version"] > row["version"]
                    or (previous["version"] == row["version"] and previous["result"] == "delivered")):
                raise ValueError("投递尝试顺序与回执不一致，请人工核对")
        previous = row
        yield row


def _checked_latest(db, day, slot, destination):
    recent = None
    for recent in _checked_attempts(db, destination, day, slot):
        pass
    return recent


def delivery_status(path, destination, *, day=None, history=False):
    """Inspect one target in a single read snapshot. Without a day, list unresolved slots only."""
    _check_destination(destination)
    with _transaction(path) as db:
        if db is None:
            raise ValueError("找不到已保存简报的研究库")
        return _delivery_rows(db, destination, day, history)


def _delivery_rows(db, destination, day, history, *, through=None):
    has_attempts = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='briefing_attempts'").fetchone()
    latest, attempts = {}, {}
    if has_attempts:
        for row in _checked_attempts(db, destination, day, through=through):
            key = row["day"], row["slot"]
            latest[key] = row
            if history:
                attempts.setdefault(key, []).append(_attempt_info(row))
    reports = []
    for stamp, slot, version in db.execute("""SELECT day,slot,max(version) FROM research_briefings
            WHERE ? IS NULL OR day BETWEEN ? AND ? GROUP BY day,slot ORDER BY day,slot""",
            (day, day, through or day)):
        recent = latest.get((stamp, slot))
        status = _delivery_state(recent, version)
        if day is None and status != "unknown":
            continue
        report = dict(day=stamp, slot=slot, current_version=version, status=status,
                      latest_attempt=_attempt_info(recent) if recent else None)
        if history:
            report["attempts"] = attempts.get((stamp, slot), [])
        reports.append(report)
    return reports


def _audit_snapshot(path, destination, start, end):
    _check_destination(destination)
    with _transaction(path) as db:
        if db is None:
            raise ValueError("找不到已保存简报的研究库")
        days = {}
        for row in _delivery_rows(db, destination, start, True, through=end):
            days.setdefault(row["day"], {})[row["slot"]] = row
        baselines = dict(db.execute("""
            SELECT b.day,b.baseline FROM research_briefings b
            JOIN (SELECT day,max(version) AS version FROM research_briefings
                  WHERE day BETWEEN ? AND ? AND slot='14:00' GROUP BY day) latest
            ON b.day=latest.day AND b.version=latest.version WHERE b.slot='14:00'
        """, (start, end)))
    return days, baselines


def audit_due(path, destination, now):
    """Read today's due slots and their verified editions in one snapshot."""
    _check_destination(destination)
    if now.utcoffset() is None:
        raise ValueError("需要带时区的核对时间")
    local = now.astimezone(timezone(timedelta(hours=8)))
    day = local.date().isoformat()
    due = [slot for slot in ("08:00", "14:00") if slot <= local.strftime("%H:%M")]
    rows, baseline = {}, None
    if due:
        with _transaction(path) as db:
            if db is None:
                raise ValueError("找不到已保存简报的研究库")
            rows = {r["slot"]: r for r in _delivery_rows(db, destination, day, True)
                    if r["slot"] in due}
            editions = _verified_editions(db, [(day, slot) for slot in rows], {})
            if "14:00" in rows:
                morning = editions[day, "14:00"][2]
                baseline = morning[0] if morning else None
    result = _audit_pair(day, rows, baseline)
    for key in ("slots", "issues"):
        result[key] = [item for item in result[key] if item["slot"] in due]
    return result


def audit_delivery_day(path, destination, day):
    """Check a morning/noon pair using only the selected target's local receipts."""
    if not day:
        raise ValueError("缺少简报业务日")
    days, baselines = _audit_snapshot(path, destination, day, day)
    return _audit_pair(day, days.get(day, {}), baselines.get(day))


def audit_delivery_range(path, destination, start: date, end: date):
    """Audit every Singapore calendar day, including days with no editions at all."""
    count = (end - start).days + 1
    if not 1 <= count <= 366:
        raise ValueError("请按先后顺序指定 1 至 366 个自然日")
    first, last = start.isoformat(), end.isoformat()
    days, baselines = _audit_snapshot(path, destination, first, last)
    flagged = []
    for offset in range(count):
        day = (start + timedelta(days=offset)).isoformat()
        report = _audit_pair(day, days.get(day, {}), baselines.get(day))
        if report["issues"]:
            flagged.append(report)
    return dict(start=first, end=last, checked_days=count, passed_days=count - len(flagged),
                flagged_days=flagged)


def _audit_pair(day, rows, baseline):
    issues, slots = [], []
    for slot in ("08:00", "14:00"):
        row = rows.get(slot)
        status = row["status"] if row else "missing"
        attempts = row["attempts"] if row else []
        delivered = [a for a in attempts if a["result"] == "delivered"]
        slots.append(dict(slot=slot, status=status, current_version=row["current_version"] if row else None,
                          attempts=len(attempts), delivered_versions=[a["version"] for a in delivered]))
        if status != "delivered":
            issues.append(dict(slot=slot, reason=status))
        if len(delivered) > 1:
            issues.append(dict(slot=slot, reason="multiple_deliveries"))
    if "14:00" in rows and (baseline is None or baseline != slots[0]["current_version"]):
        issues.append(dict(slot="14:00", reason="baseline_mismatch"))
    if all(slot["status"] == "delivered" for slot in slots):
        morning = rows["08:00"]["latest_attempt"]
        afternoon = rows["14:00"]["latest_attempt"]
        # SQLite timestamps have second precision. Attempt IDs break same-second ties.
        if (morning["attempt"] >= afternoon["attempt"] or
                morning["resolved_at_utc"] > afternoon["started_at_utc"]):
            issues.append(dict(slot="14:00", reason="order_unconfirmed"))
    return dict(day=day, slots=slots, baseline=baseline, issues=issues)


def _receipt_snapshot(db, destination):
    """Include private references in memory only, never in the comparison report."""
    attempts = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='briefing_attempts'").fetchone():
        for row in _checked_attempts(db, destination):
            key = row["day"], row["slot"]
            # The derived "uses" column can vary when another slot is still unresolved.
            attempts.setdefault(key, {})[row["id"]] = dict(
                version=row["version"], started_at=row["started_at"], result=row["result"],
                evidence=row["evidence"], resolved_at=row["resolved_at"])
    return attempts


def _verified_editions(db, keys, attempts):
    """Verify each relevant body once, including the exact morning cited by a noon edition."""
    verified = {}

    def reference(day, slot, version):
        key = day, slot, version
        if key not in verified:
            row = db.execute("""SELECT content,digest,baseline FROM research_briefings
                                WHERE day=? AND slot=? AND version=?""", key).fetchone()
            if not row or not isinstance(row["content"], str) or content_digest(row["content"]) != row["digest"]:
                raise ValueError("简报原文缺失或与归档摘要不一致，请人工核对")
            baseline = row["baseline"]
            morning = None
            if baseline is not None:
                if slot != "14:00" or type(baseline) is not int or baseline < 1:
                    raise ValueError("简报基线版本异常，请人工核对")
                morning = reference(day, "08:00", baseline)
            verified[key] = version, row["digest"], morning
        return verified[key]

    latest = {}
    for key in keys:
        version = db.execute("SELECT max(version) FROM research_briefings WHERE day=? AND slot=?", key).fetchone()[0]
        if version is not None:
            latest[key] = reference(*key, version)
        for attempt in attempts.get(key, {}).values():
            attempt["edition"] = reference(*key, attempt["version"])
    return latest


def compare_delivery(current, restored, destination):
    """Inspect slots attempted in either database before switching to a restored copy."""
    _check_destination(destination)
    if current.samefile(restored):
        raise ValueError("请使用独立的研究库和恢复副本")
    with _transaction(current) as live, _transaction(restored) as copy:
        if live is None or copy is None:
            raise ValueError("找不到已保存简报的研究库")
        attempts = _receipt_snapshot(live, destination)
        old_attempts = _receipt_snapshot(copy, destination)
        keys = attempts.keys() | old_attempts.keys()
        versions = _verified_editions(live, keys, attempts)
        old_versions = _verified_editions(copy, keys, old_attempts)
    issues = []
    for key in sorted(keys):
        left, right = attempts.get(key, {}), old_attempts.get(key, {})
        missing = len(left.keys() - right.keys())
        extra = len(right.keys() - left.keys())
        changed = sum(left[n] != right[n] for n in left.keys() & right.keys())
        edition_changed = versions.get(key) != old_versions.get(key)
        unknown = any(row["result"] is None for group in (left, right) for row in group.values())
        if missing or extra or changed or edition_changed or unknown:
            issues.append(dict(day=key[0], slot=key[1], missing=missing, extra=extra,
                               changed=changed, edition_changed=edition_changed, unknown=unknown))
    return dict(checked=len(keys), issues=issues)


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
        return _reserve(db, day, slot, version, destination)


def delivery_text(path, day, slot, version, digest):
    row = edition(path, day, slot, version)
    if not row or content_digest(row["content"]) != digest:
        raise ValueError("简报已变更，请重新预检")
    text = row["content"].removeprefix("\ufeff").strip()
    if not text or len(json.dumps({"text": text}, ensure_ascii=False).encode()) > 19000:
        raise ValueError("简报为空或超出单条文本容量，请先修订原文")
    return text


def prepare_delivery(path, day, slot, version, destination, *, reserve=False,
                     expected_digest=None, expected_context=None):
    """Check one daily handoff. Only explicit reservation changes the local DB."""
    _check_destination(destination)
    if not path.is_file():
        raise ValueError("找不到简报库")
    with _transaction(path, write=reserve) as db:
        rows = {} if db is None else {
            row["slot"]: row for row in _delivery_rows(db, destination, day, True)
        }
        item = rows.get(slot)
        if not item or item["current_version"] != version:
            raise ValueError("请重新确认当日最新版本")
        editions = _verified_editions(db, [(day, key) for key in rows], {})
        _, digest, baseline = editions[day, slot]
        if expected_digest is not None and expected_digest != digest:
            raise ValueError("简报内容已变更，请重新核对")
        reason = None
        if item["status"] == "unknown":
            reason = "unknown"
        elif any(a["result"] == "delivered" for a in item["attempts"]):
            reason = "already_delivered"
        elif slot == "14:00":
            morning = rows.get("08:00")
            if not morning or baseline != editions.get((day, "08:00")):
                reason = "baseline_mismatch"
            elif morning["status"] != "delivered" or sum(
                a["result"] == "delivered" for a in morning["attempts"]
            ) != 1:
                reason = "morning_unconfirmed"
        context = dict(previous=item["latest_attempt"])
        if slot == "14:00":
            context.update(morning=rows.get("08:00", {}).get("latest_attempt"),
                           baseline_version=baseline[0] if baseline else None,
                           baseline_digest=baseline[1] if baseline else None)
        if reason is None and expected_context is not None and context != expected_context:
            reason = "preview_changed"
        result = dict(day=day, slot=slot, version=version, digest=digest, context=context,
                      ready=reason is None, reason=reason, reserved=False)
        if reserve and reason is None:
            result.update(_reserve(db, day, slot, version, destination))
        return result


def _reserve(db, day, slot, version, destination):
    db.execute("""CREATE TABLE IF NOT EXISTS briefing_attempts (
        id INTEGER PRIMARY KEY, day TEXT NOT NULL, slot TEXT NOT NULL, version INTEGER NOT NULL,
        destination TEXT NOT NULL, started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        result TEXT CHECK(result IN ('delivered','not_delivered')),
        evidence TEXT, resolved_at TEXT,
        FOREIGN KEY(day,slot,version) REFERENCES research_briefings(day,slot,version))""")
    db.execute("""CREATE INDEX IF NOT EXISTS briefing_target
               ON briefing_attempts(day,slot,destination,id)""")
    # A correction cannot bypass an unknown receipt for the same time slot.
    recent = _checked_latest(db, day, slot, destination)
    if _delivery_state(recent, version) in ("unknown", "delivered"):
        return dict(attempt=recent["id"], version=recent["version"],
                    status=recent["result"] or "unknown", reserved=False)
    key = db.execute("""INSERT INTO briefing_attempts(day,slot,version,destination)
        VALUES (?,?,?,?)""", (day, slot, version, destination)).lastrowid
    _checked_latest(db, day, slot, destination)
    return dict(attempt=key, version=version, status="unknown", reserved=True)


@dataclass(frozen=True)
class DeliveryTarget:
    destination: str
    day: str
    slot: str
    version: int


def resolve_delivery(path, attempt, result, evidence, *, expected=None):
    """Record a verified receipt reference, never infer success from content generation."""
    if result not in ("delivered", "not_delivered") or not _valid_evidence(evidence):
        raise ValueError("须核实是否送达并提供回执依据")
    if not path.exists():
        raise ValueError("没有该次投递记录")
    with _transaction(path, write=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='briefing_attempts'").fetchone():
            raise ValueError("没有该次投递记录")
        row = db.execute("SELECT * FROM briefing_attempts WHERE id=?", (attempt,)).fetchone()
        if row is None:
            raise ValueError("没有该次投递记录")
        if expected is not None and expected != DeliveryTarget(
                row["destination"], row["day"], row["slot"], row["version"]):
            raise ValueError("目标、日期、时段或版本与投递尝试不匹配")
        _checked_latest(db, row["day"], row["slot"], row["destination"])
        if row["result"] is not None:
            if row["result"] != result or row["evidence"] != evidence:
                raise ValueError("回执与已核实结果冲突")
            return False
        if db.execute("SELECT 1 FROM briefing_attempts WHERE destination=? AND evidence=?",
                      (row["destination"], evidence)).fetchone():
            raise ValueError("该回执已经关联另一投递记录")
        db.execute("""UPDATE briefing_attempts SET result=?,evidence=?,resolved_at=CURRENT_TIMESTAMP
                   WHERE id=?""", (result, evidence, attempt))
        _checked_latest(db, row["day"], row["slot"], row["destination"])
        return True
