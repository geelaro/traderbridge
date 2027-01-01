"""Opt-in PIT collection and verification of already confirmed research events."""
import asyncio
import json
import logging
import os
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from uuid import uuid4

from fastapi import HTTPException

from api.schemas.research_validation import Watch
from data.cache import default_db_path
from data.r18_forward import CHECK_SECONDS as INTERVAL
from data import pios_validation_snapshot as snap

logger = logging.getLogger(__name__)
RUNNING_TIMEOUT = 300


def next_check(cfg):
    # Existing schedules stored only a due time, calculated with the old 5-minute interval.
    due = cfg.get("due", 0)
    return due - cfg.get("interval", 300) + INTERVAL if due else 0


def path(suffix=".r18.db"):
    target = default_db_path()
    file = target.with_name(target.name + suffix)
    if file.is_symlink() or (file.exists() and file.stat().st_nlink != 1):
        raise ValueError("invalid collector store")
    return file


def settings():
    file = path()
    if not file.exists():
        return {}
    with closing(sqlite3.connect(file.as_uri()+"?mode=ro", uri=True)) as db:
        row = db.execute("SELECT payload FROM collector WHERE id=1").fetchone()
        return json.loads(row[0]) if row else {}


def change(update):
    with closing(sqlite3.connect(path(), timeout=3)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS collector(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        row = db.execute("SELECT payload FROM collector WHERE id=1").fetchone()
        data = json.loads(row[0]) if row else {}
        update(data)
        db.execute("INSERT OR REPLACE INTO collector VALUES(1,?)", (json.dumps(data),))
        db.commit()


def available():
    return os.getenv("TRADERBRIDGE_SANDBOX") != "1"


def status(active):
    from data.r18_forward import latest, research_target
    cfg = settings()
    problem = ""
    key = None
    receipt = None
    strategy = None
    try:
        db, key = research_target()
        head, prior, result = latest(db)
        rows = prior["rows"]
        strategy = dict(run_id=key, head=head, count=len(rows), side=prior.get("side"),
                        day=rows[-1]["day"] if rows else None,
                        state=result.get("state", "WAITING_INPUT"))
        file = snap.safe(db.parent / "watch.json")
        if file.exists():
            row = json.loads(file.read_bytes(), object_pairs_hook=snap.unique)
            if row["run_id"] != key:
                raise ValueError()
            receipt = Watch.model_validate(row)
    except Exception:
        problem = "请检查 L1 研究库、冻结协议与采集回执。"
    enabled = cfg.get("enabled") is True
    if enabled and key and cfg["run"] != key:
        problem = "研究运行编号已改变，请关闭自动采集后重新启用。"
    if not available():
        problem = "当前为隔离环境，采集已停用。"
    return dict(enabled=enabled, active=active and available(), revision=cfg.get("revision",""),
                problem=problem, watch=receipt, strategy=strategy, interval=INTERVAL,
                next_check=next_check(cfg) if enabled and active and not problem else None,
                running=cfg.get("started",0) > time.time()-RUNNING_TIMEOUT,
                last=cfg.get("last") if cfg.get("run")==key else None)


def configure(enabled, revision):
    from data.r18_forward import research_target
    key = research_target()[1] if enabled else None

    def save(cfg):
        if cfg.get("revision","") != revision:
            raise HTTPException(409, "设置已更新，请刷新后重试")
        if enabled and cfg.get("run") != key:
            cfg.clear()
        cfg.update(enabled=enabled, revision=uuid4().hex, due=0)
        if enabled:
            cfg["run"] = key
    change(save)


def execute(stop, *, manual=False, revision=None):
    from data.r18_forward import checkpoint, research_target, monitor_approved
    if not available() or stop.is_set():
        return
    # A separate OS-released lease keeps configuration changes responsive during HTTP.
    with closing(sqlite3.connect(path(".r18-worker.db"), timeout=0)) as lease:
        try:
            lease.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            if manual:
                raise HTTPException(409, "采集正在进行，请稍后刷新") from None
            return
        cfg = settings()
        enabled = cfg.get("enabled") is True
        if not manual and (not enabled or time.time() < next_check(cfg)):
            return
        token = cfg.get("revision","")
        if manual and revision != token:
            raise HTTPException(409, "设置已更新，请刷新后重试")
        key = cfg.get("run") if enabled else research_target()[1]
        if not key or (enabled and not token):
            raise ValueError("collector requires a bound research run")

        def allowed():
            return not stop.is_set() and available() and settings().get("revision","") == token

        if not allowed():
            return
        change(lambda data: data.update(started=time.time()))
        outcome = "failed"
        captured = {}
        try:
            report = checkpoint(True, monitor=None if manual else monitor_approved,
                                manual=manual, allowed=allowed, run_id=key)
            captured = report["capture"]
            if not allowed():
                outcome = "stopped"
            elif any(item != "OBSERVED" or report["feeds"].get(symbol) != "TIMELY"
                     for symbol, item in captured.items()):
                outcome = "partial"
            elif captured:
                outcome = "collected"
            else:
                outcome = "unchanged"
        except Exception:
            logger.warning("R18 public receipt collection failed")
        finally:
            def finish(data):
                data.pop("started", None)
                if data.get("revision","") == token:
                    data.update(run=key, last=dict(at=time.time(), manual=manual,
                                                  outcome=outcome, capture=captured))
                    if not manual:
                        data.update(due=time.time()+INTERVAL, interval=INTERVAL)
            change(finish)


def poll(stop):
    try:
        if not available() or stop.is_set() or not path().exists():
            return
        cfg = settings()
        if cfg.get("enabled") is True and time.time() >= next_check(cfg):
            execute(stop)
    except Exception:
        logger.warning("R18 collector configuration unavailable")


@asynccontextmanager
async def lifespan(app, stop):
    wake = asyncio.Event()
    app.state.r18 = (stop, wake)

    async def supervise():
        while not stop.is_set():
            wake.clear()
            await asyncio.to_thread(poll, stop)
            try:
                await asyncio.wait_for(wake.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass

    task = asyncio.create_task(supervise())
    try:
        yield
    finally:
        stop.set()
        wake.set()
        await task
        app.state.r18 = None
