"""One interruptible archive scheduler per Dashboard database."""

import asyncio
import os
import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import datetime, timedelta
from threading import Event, Thread
from zoneinfo import ZoneInfo

from api.book_setup import LocalOwner, book_path
from api.services.wealth import archive_close
from api.dependencies import get_config
from api.services.daily_archive import archive
from data import DataProvider, briefings
from data.cache import CacheManager
from utils import get_logger
from utils.market_calendar import latest_close

BEIJING = ZoneInfo("Asia/Shanghai")
logger = get_logger("daily_archive")


def due_slot(now):
    local = now.astimezone(BEIJING)
    slot = local.replace(hour=6, minute=30, second=0, microsecond=0)
    return slot if local >= slot else slot - timedelta(days=1)


def run(day, *, replace=False):
    with closing(CacheManager()) as cache:
        try:
            result = archive(get_config(), day, cache,
                             DataProvider(cache=cache), replace=replace)
        finally:
            try:
                path = book_path()
                if path and path.exists() and (os.getenv("TRADERBRIDGE_OWNER_PASSWORD") or LocalOwner(path).verifier):
                    if archive_close(path, cache.db_path, day):
                        logger.info("%s 已归档分户收盘估值", day)
            except Exception:
                logger.warning("%s 本地财富估值归档失败，请核对账本与行情缓存", day)
        if result is None:
            logger.info("%s 已归档，跳过", day)
            return
        count, gaps = result
        logger.info("%s 归档完成，%d 条策略信号，数据库 %s", day, count, cache.db_path)
        if gaps:
            logger.warning("%s 归档存在缺口 %s", day, gaps)


def check_briefings(now, destination, previous):
    """Log status changes only. Never reserve a delivery or load transport credentials."""
    try:
        with closing(CacheManager()) as cache:
            report = briefings.audit_due(cache.db_path, destination, now)
    except Exception:
        if previous != "unavailable":
            logger.warning("晨午报核对失败，请检查研究库、目标代号与归档内容")
        return "unavailable"
    if report != previous and report["slots"]:
        log = logger.warning if report["issues"] else logger.info
        log("晨午报回执核对 %s", report)
    return report


def schedule(stop):
    last = None
    destination = os.getenv("TRADERBRIDGE_BRIEFING_AUDIT_TARGET")
    previous = None
    while not stop.is_set():
        now = datetime.now(BEIJING)
        if destination:
            previous = check_briefings(now, destination, previous)
        slot = due_slot(now)
        upcoming = slot + timedelta(days=1)
        if slot != last:
            try:
                run(latest_close(slot))
            except Exception:
                logger.exception("%s 归档失败", slot)
            last = slot
            logger.info("下次归档 %s", upcoming.isoformat())
        stop.wait(min(60, max(0, (upcoming - datetime.now(BEIJING)).total_seconds())))


def supervise(stop):
    # Lock a separate file so API workers never block the trading database.
    # SQLite releases the lock even when the owning worker crashes.
    path = str(CacheManager().db_path) + ".archive.db"
    while not stop.is_set():
        try:
            with closing(sqlite3.connect(path, timeout=0)) as lock:
                lock.execute("BEGIN EXCLUSIVE")
                schedule(stop)
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                logger.exception("无法启动每日归档")
            stop.wait(15)


@asynccontextmanager
async def lifespan(app):
    if os.getenv("TRADERBRIDGE_DAILY_ARCHIVE", "1") == "0":
        yield
        return
    stop = Event()
    worker = Thread(target=supervise, args=(stop,), name="daily-archive", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        await asyncio.to_thread(worker.join)
