"""Offline reconciliation staging only. No credentials, broker adapter or ledger writer."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from importlib import import_module
from itertools import chain
from functools import partial
import hashlib
import json
import sqlite3
import time


@dataclass(frozen=True)
class Scope:
    source: str
    account: str
    currency: str


@dataclass(frozen=True)
class Page:
    scope: Scope
    previous: str
    cursor: str
    as_of: int
    complete: bool
    positions: tuple[tuple[str, str], ...]
    fills: tuple[tuple[str, int, str, int, str, str, str, str], ...]


def _core():
    try:
        core = import_module("pios_core")
    except ImportError as exc:
        raise RuntimeError("核对需要 pios_core 0.10.0") from exc
    if getattr(core, "API_VERSION", None) != 1 or not callable(getattr(core, "reconcile_fills", None)):
        raise RuntimeError("核对需要 pios_core 0.10.0")
    return core


def _identifier(value):
    return isinstance(value, str) and value and value.isprintable() and value.strip() == value


def _positions(rows):
    if any(not _identifier(symbol) or not isinstance(quantity, str) for symbol, quantity in rows):
        raise ValueError("持仓标的或数量格式无效")


def _origin(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if tables != {"origin", "attempts", "pages"}:
        raise ValueError("不是独立核对文件")
    rows = db.execute("SELECT source,account,currency,since,positions FROM origin").fetchmany(2)
    if len(rows) != 1:
        raise ValueError("核对文件期初不唯一")
    source, account, currency, since, opening = rows[0]
    return Scope(source, account, currency), since, [tuple(r) for r in json.loads(opening)]


@contextmanager
def _reader(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        yield db


def status(path, *, history=False):
    """Local metadata remains available with no extension or source connection."""
    with _reader(path) as db:
        scope, since, _ = _origin(db)
        cursor, as_of = _checkpoint(db)
        pages, duplicates = db.execute("SELECT count(*),coalesce(sum(duplicates),0) FROM pages").fetchone()
        last = db.execute("SELECT result,recorded_at FROM attempts ORDER BY id DESC LIMIT 1").fetchone()
        matched = db.execute("SELECT recorded_at FROM attempts WHERE result='matched' ORDER BY id DESC LIMIT 1").fetchone()
        extra = {}
        if history:
            extra["checkpoints"] = [
                dict(cursor=key, as_of=stamp, duplicates=dups)
                for key, stamp, dups in db.execute("SELECT cursor,as_of,duplicates FROM pages ORDER BY id")
            ]
            extra["attempts"] = [
                dict(previous=prev, result=result, recorded_at_utc=stamp)
                for prev, result, stamp in db.execute("SELECT previous,result,recorded_at FROM attempts ORDER BY id")
            ]
        return dict(scope=scope, since=since, cursor=cursor, as_of=as_of if pages else None, **extra,
                    batches=pages, duplicates=duplicates, last_success_utc=matched[0] if matched else None,
                    last_result=last[0] if last else None, last_attempt_utc=last[1] if last else None)


@dataclass(frozen=True)
class Replay:
    scope: Scope
    since: int
    opening: list
    history: list
    # Each boundary indexes the same append-only list of revisions. No per-page history copies.
    checkpoints: list[tuple[Page, int]]
    last_result: str | None
    recorded_at: dict[str, str]

    @property
    def latest(self):
        return self.checkpoints[-1][0] if self.checkpoints else None

    @property
    def batches(self):
        return len(self.checkpoints)


def verify(path):
    """Replay each checkpoint separately so later corrections cannot hide old discrepancies."""
    replay = verified_replay(path)
    return dict(batches=replay.batches, revisions=len(replay.history),
                cursor=replay.latest.cursor if replay.latest else "")


def verified_replay(path):
    """Read all marks, accepted revisions and the latest attempt in one transaction."""
    with _reader(path) as db:
        return _verified(db)


def _verified(db):
    core = _core()
    checkpoints = []
    scope, since, opening = _origin(db)
    _validate_opening(scope, since, opening)
    last, previous, history = since, "", []
    for key, cursor, as_of, positions, accepted in db.execute(
            "SELECT id,cursor,as_of,positions,accepted FROM pages ORDER BY id"):
        page = Page(scope, previous, cursor, as_of, True, tuple(map(tuple, json.loads(positions))),
                    tuple(map(tuple, json.loads(accepted))))
        _validate(page, scope, previous, last, as_of, 0)
        _, duplicates, gaps = core.reconcile_fills(opening, list(page.positions), history,
                                                   list(page.fills), since, as_of)
        if duplicates or gaps:
            raise ValueError(f"第 {key} 批存在重复入账或持仓差异")
        history.extend(page.fills)
        checkpoints.append((page, len(history)))
        previous, last = cursor, as_of
    successes = list(db.execute("SELECT previous,recorded_at FROM attempts WHERE result='matched' ORDER BY id"))
    if len(successes) != len(checkpoints):
        raise ValueError("成功记录与批次数不一致")
    recorded_at = {}
    for (page, _), (prior, stamp) in zip(checkpoints, successes):
        if prior != page.previous:
            raise ValueError("成功记录与批次前序游标不一致")
        recorded_at[page.cursor] = stamp
    attempt = db.execute("SELECT result FROM attempts ORDER BY id DESC LIMIT 1").fetchone()
    return Replay(scope, since, opening, history, checkpoints, attempt[0] if attempt else None, recorded_at)


def _validate_opening(scope, since, positions):
    if not all(_identifier(k) for k in (scope.source, scope.account, scope.currency)) or (
            type(since) is not int or not 0 <= since < 2**63-1):
        raise ValueError("核对范围或时间无效")
    _positions(positions)
    # Validate symbol uniqueness and fixed-point quantities before creating the file.
    _core().reconcile_fills(list(positions), list(positions), [], [], since, since+1)


def initialize(path, scope, since, positions):
    """Only create a fresh rehearsal file. Never reuse an existing book."""
    positions = tuple(positions)
    _validate_opening(scope, since, positions)
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE origin(source TEXT,account TEXT,currency TEXT,
                       since INTEGER,positions TEXT)""")
        db.execute("INSERT INTO origin VALUES (?,?,?,?,?)", (scope.source, scope.account,
                   scope.currency, since, json.dumps(positions)))
        db.execute("""CREATE TABLE pages(id INTEGER PRIMARY KEY,cursor TEXT UNIQUE,
                   as_of INTEGER,positions TEXT,accepted TEXT,duplicates INTEGER,receipt TEXT)""")
        db.execute("""CREATE TABLE attempts(id INTEGER PRIMARY KEY,previous TEXT,
                   result TEXT,recorded_at TEXT DEFAULT CURRENT_TIMESTAMP)""")


def _has_receipts(db):
    return any(row[1] == "receipt" for row in db.execute("PRAGMA table_info(pages)"))


def _receipt_digest(page, accepted, duplicates):
    # Include the original ordered input (even discarded duplicates) and
    # the saved projection. Whitespace and JSON object key order are irrelevant.
    data = ["v1", page.scope.source, page.scope.account, page.scope.currency,
            page.previous, page.cursor, page.as_of, page.complete, page.positions,
            page.fills, accepted, duplicates]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def _receipt_index(db):
    # Capture the replay and receipts together. Release SQLite before any file I/O.
    replay = _verified(db)
    checkpoints = {p.cursor: p for p, _ in replay.checkpoints}
    receipts = {}
    if _has_receipts(db):
        receipts = {key: (digest, count) for key, digest, count in
                    db.execute("SELECT cursor,receipt,duplicates FROM pages")}
    return replay, checkpoints, receipts


def receipt(path, page):
    """Resolve an uncertain local commit without submitting the file again."""
    with _reader(path) as db:
        index = _receipt_index(db)
    return _receipt(*index, page)


def _receipt(replay, checkpoints, receipts, page):
    if page.scope != replay.scope:
        raise ValueError("批次来源、账户或币种与期初不一致")
    if not _identifier(page.cursor) or page.complete is not True:
        raise ValueError("请提供完整批次和有效的同步位置")
    saved = checkpoints.get(page.cursor)
    if saved is None:
        return dict(cursor=page.cursor, result="not_found", matched=False)
    digest, duplicates = receipts.get(page.cursor, (None, None))
    if digest is None:
        raise ValueError("该批次没有文件回执，无法确认原始内容，请人工核对")
    if (page.previous, page.as_of, page.positions) != (saved.previous, saved.as_of, saved.positions) or (
            digest != _receipt_digest(page, saved.fills, duplicates)):
        return dict(cursor=page.cursor, result="conflict", matched=False)
    return dict(cursor=page.cursor, result="confirmed", matched=True, accepted=len(saved.fills),
                duplicates=duplicates, recorded_at_utc=replay.recorded_at[page.cursor])


def _retry_limit(retries):
    if type(retries) is not int or not 0 <= retries <= 3:
        raise ValueError("读取重试次数须为 0 至 3")


def _failure(db, cursor, exc):
    # Never store an adapter message, a path or a payload in the audit log.
    with db:
        db.execute("INSERT INTO attempts(previous,result) VALUES (?,?)", (cursor, type(exc).__name__))


def _read(db, cursor, scope, authorized, read, retries):
    """Only retry a source read. Never repeat a write or resolve an unknown commit here."""
    for attempt in range(retries + 1):
        _check(scope, authorized)
        try:
            page = read()
        except (TimeoutError, ConnectionError) as exc:
            if attempt == retries:
                raise
            _failure(db, cursor, exc)
            time.sleep(2 ** attempt)
            continue
        _check(scope, authorized)
        return page


def resume(path, scope, authorized, readers, clock, max_age, *, retries=0):
    """Skip an exact saved prefix, then commit each new local batch independently."""
    _retry_limit(retries)
    _check(scope, authorized)
    readers = iter(readers)
    previous = None
    skipped = saved = 0
    # Index the verified history once, even when retrying a long list of files.
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=rw", uri=True)) as db:
        with db:
            db.execute("BEGIN")
            version = db.execute("PRAGMA data_version").fetchone()
            index = _receipt_index(db)
        replay = index[0]
        if replay.scope != scope:
            raise PermissionError("核对文件与授权范围不符")
        cursor = replay.latest.cursor if replay.latest else ""
        for read in readers:
            try:
                page = _read(db, cursor, scope, authorized, read, retries)
            except (OSError, ValueError, TypeError, OverflowError, RuntimeError) as exc:
                _failure(db, cursor, exc)
                raise
            if db.execute("PRAGMA data_version").fetchone() != version:
                raise ValueError("核对进度已变化，请重试")
            if previous is not None and page.previous != previous:
                raise ValueError("恢复批次不连续，请检查文件顺序")
            result = _receipt(*index, page)
            if result["result"] == "conflict":
                raise ValueError("已保存批次与原件冲突，请人工核对")
            if not result["matched"]:
                break
            previous = page.cursor
            skipped += 1
        else:
            return dict(cursor=cursor, skipped=skipped, saved=0, matched=True, gaps=[])

    def read_new(read, cursor, key, expected):
        if expected != cursor:
            raise ValueError("核对进度已变化，请重试")
        candidate = read()
        if candidate.previous != cursor:
            raise ValueError("恢复批次与成功位置不连续，请检查 status 和文件顺序")
        return candidate

    # advance checks the grant before and after each read, and records failed attempts.
    for read in chain((lambda: page,), readers):
        outcome = advance(path, scope, authorized, partial(read_new, read, cursor), clock, max_age,
                          retries=retries)
        if outcome["gaps"]:
            return dict(cursor=cursor, skipped=skipped, saved=saved, matched=False, gaps=outcome["gaps"])
        cursor = outcome["cursor"]
        saved += 1
    return dict(cursor=cursor, skipped=skipped, saved=saved, matched=True, gaps=[])


def _checkpoint(db):
    last = db.execute("SELECT cursor,as_of FROM pages ORDER BY id DESC LIMIT 1").fetchone()
    return last or ("", db.execute("SELECT since FROM origin").fetchone()[0])


def _check(scope, authorized):
    if authorized(scope) is not True:
        raise PermissionError("未授权读取该账户或授权已撤销")


def _validate(page, scope, previous, last, now, max_age):
    if page.scope != scope:
        raise ValueError("批次来源、账户或币种与期初不一致")
    if page.complete is not True:
        raise ValueError("批次不完整，请提供完整快照及对应成交")
    if page.previous != previous:
        raise ValueError("批次起点与上次成功位置不符，请用 status 核对 cursor，避免重复提交")
    if not _identifier(page.cursor) or page.cursor == previous:
        raise ValueError("缺少新的同步位置")
    if type(page.as_of) is not int or page.as_of <= last:
        raise ValueError("快照时间须晚于上次成功核对的时点")
    if page.as_of > now:
        raise ValueError("快照来自未来，请检查 UTC 秒数")
    if now-page.as_of > max_age:
        raise ValueError("快照已过期，请获取符合时效要求的快照")
    _positions(page.positions)
    for ref, version, symbol, at, side, qty, price, fee in page.fills:
        if type(version) is not int or type(at) is not int or not _identifier(ref) or not _identifier(symbol):
            raise ValueError("成交编号、修订或时点无效")


def advance(path, scope, authorized, read_page, clock, max_age, *, retries=0):
    """One complete batch per attempt. The caller supplies a revocable read-only grant."""
    _retry_limit(retries)
    _check(scope, authorized)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=rw", uri=True)) as db:
        # Verify one consistent snapshot before reading the source. Release the
        # read lock during I/O and reject intervening commits, even at the same cursor.
        with db:
            db.execute("BEGIN")
            version = db.execute("PRAGMA data_version").fetchone()
            stored, _, _ = _origin(db)
            if stored != scope:
                raise PermissionError("核对文件与授权范围不符")
            replay = _verified(db)
            previous, last = _checkpoint(db)
        try:
            page = _read(db, previous, scope, authorized, partial(read_page, scope, previous), retries)
            _validate(page, scope, previous, last, clock(), max_age)
            with db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("PRAGMA data_version").fetchone() != version or _checkpoint(db) != (previous, last):
                    raise ValueError("核对进度已变化，请重试")
                accepted, duplicates, gaps = _core().reconcile_fills(
                    replay.opening, list(page.positions), replay.history, list(page.fills), replay.since, page.as_of)
                payload = [page.fills[i] for i in accepted]
                digest = _receipt_digest(page, payload, duplicates) if not gaps else None
                _check(scope, authorized)
                _validate(page, scope, previous, last, clock(), max_age)
                if gaps:
                    db.execute("INSERT INTO attempts(previous,result) VALUES (?,'mismatch')", (previous,))
                    return dict(cursor=previous, gaps=gaps, accepted=0, duplicates=duplicates)
                if not _has_receipts(db):
                    db.execute("ALTER TABLE pages ADD COLUMN receipt TEXT")
                db.execute("""INSERT INTO pages(cursor,as_of,positions,accepted,duplicates,receipt)
                              VALUES (?,?,?,?,?,?)""", (page.cursor, page.as_of, json.dumps(page.positions),
                              json.dumps(payload), duplicates, digest))
                db.execute("INSERT INTO attempts(previous,result) VALUES (?,'matched')", (previous,))
            return dict(cursor=page.cursor, gaps=[], accepted=len(payload), duplicates=duplicates)
        except (OSError, ValueError, TypeError,
                ImportError, OverflowError, RuntimeError, sqlite3.IntegrityError) as exc:
            _failure(db, previous, exc)
            raise
