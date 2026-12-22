"""Offline reconciliation staging only. No credentials, broker adapter or ledger writer."""
from contextlib import closing
from dataclasses import dataclass
from importlib import import_module
import json
import sqlite3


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


def initialize(path, scope, since, positions):
    """Only create a fresh rehearsal file. Never reuse an existing book."""
    if not all((scope.source, scope.account, scope.currency)) or type(since) is not int or since < 0:
        raise ValueError("核对范围或时间无效")
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE origin(source TEXT,account TEXT,currency TEXT,
                       since INTEGER,positions TEXT)""")
        db.execute("INSERT INTO origin VALUES (?,?,?,?,?)", (scope.source, scope.account,
                   scope.currency, since, json.dumps(positions)))
        db.execute("""CREATE TABLE pages(id INTEGER PRIMARY KEY,cursor TEXT UNIQUE,
                   as_of INTEGER,positions TEXT,accepted TEXT,duplicates INTEGER)""")
        db.execute("""CREATE TABLE attempts(id INTEGER PRIMARY KEY,previous TEXT,
                   result TEXT,recorded_at TEXT DEFAULT CURRENT_TIMESTAMP)""")


def _checkpoint(db):
    last = db.execute("SELECT cursor,as_of FROM pages ORDER BY id DESC LIMIT 1").fetchone()
    return last or ("", db.execute("SELECT since FROM origin").fetchone()[0])


def _check(scope, authorized):
    if authorized(scope) is not True:
        raise PermissionError("未授权读取该账户或授权已撤销")


def _validate(page, scope, previous, last, now, max_age):
    if page.scope != scope or page.previous != previous or page.complete is not True:
        raise ValueError("来源、账户、币种、同步位置不符或结果不完整")
    if type(page.cursor) is not str or not page.cursor or page.cursor == previous:
        raise ValueError("缺少新的同步位置")
    if type(page.as_of) is not int or page.as_of <= last or not 0 <= now-page.as_of <= max_age:
        raise ValueError("快照过期、乱序或来自未来")
    for ref, version, symbol, at, side, qty, price, fee in page.fills:
        if type(version) is not int or type(at) is not int or not ref or not symbol:
            raise ValueError("成交编号、修订或时点无效")


def advance(path, scope, authorized, read_page, clock, max_age):
    """One complete batch per attempt. The caller supplies a revocable read-only grant."""
    _check(scope, authorized)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=rw", uri=True)) as db:
        source, account, currency, since, opening = db.execute("SELECT * FROM origin").fetchone()
        if Scope(source, account, currency) != scope:
            raise PermissionError("核对文件与授权范围不符")
        previous, last = _checkpoint(db)
        try:
            _check(scope, authorized)
            page = read_page(scope, previous)
            _check(scope, authorized)
            _validate(page, scope, previous, last, clock(), max_age)
            with db:
                db.execute("BEGIN IMMEDIATE")
                if _checkpoint(db) != (previous, last):
                    raise ValueError("核对进度已变化，请重试")
                rows = db.execute("SELECT accepted FROM pages ORDER BY id")
                history = [tuple(fill) for row in rows for fill in json.loads(row[0])]
                core = import_module("pios_core")
                if core.API_VERSION != 1 or not hasattr(core, "reconcile_fills"):
                    raise RuntimeError("核对需要 pios_core 0.10.0")
                accepted, duplicates, gaps = core.reconcile_fills(
                    [tuple(r) for r in json.loads(opening)], list(page.positions), history,
                    list(page.fills), since, page.as_of)
                if gaps:
                    db.execute("INSERT INTO attempts(previous,result) VALUES (?,'mismatch')", (previous,))
                    return dict(cursor=previous, gaps=gaps, accepted=0, duplicates=duplicates)
                payload = [page.fills[i] for i in accepted]
                _check(scope, authorized)
                _validate(page, scope, previous, last, clock(), max_age)
                db.execute("""INSERT INTO pages(cursor,as_of,positions,accepted,duplicates)
                              VALUES (?,?,?,?,?)""", (page.cursor, page.as_of, json.dumps(page.positions),
                              json.dumps(payload), duplicates))
                db.execute("INSERT INTO attempts(previous,result) VALUES (?,'matched')", (previous,))
            return dict(cursor=page.cursor, gaps=[], accepted=len(payload), duplicates=duplicates)
        except (TimeoutError, ConnectionError, PermissionError, ValueError, TypeError,
                ImportError, OverflowError, RuntimeError, sqlite3.IntegrityError) as exc:
            # Keep failure class only. Adapter errors may contain sensitive identifiers.
            with db:
                db.execute("INSERT INTO attempts(previous,result) VALUES (?,?)", (previous, type(exc).__name__))
            raise
