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
from api.services import scheduled_delivery
from data import DataProvider, briefings
from data.cache import CacheManager
from utils import get_logger
from utils.market_calendar import latest_close

BEIJING = ZoneInfo("Asia/Shanghai")
logger = get_logger("daily_archive")
_RETRY_MINUTES = (1, 5, 15)


def due_slot(now):
    local = now.astimezone(BEIJING)
    slot = local.replace(hour=6, minute=30, second=0, microsecond=0)
    return slot if local >= slot else slot - timedelta(days=1)


def run(day, *, replace=False) -> bool:
    """Return False on a valuation exception. Existing or ineligible days are complete."""
    valuation_ok = True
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
                valuation_ok = False
                logger.warning("%s 本地财富估值归档失败，请核对账本与行情缓存", day)
        if result is None:
            logger.info("%s 已归档，跳过", day)
            return valuation_ok
        count, gaps = result
        logger.info("%s 归档完成，%d 条策略信号，数据库 %s", day, count, cache.db_path)
        if gaps:
            logger.warning("%s 归档存在缺口 %s", day, gaps)
        return valuation_ok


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
    slot = None
    destination = os.getenv("TRADERBRIDGE_BRIEFING_AUDIT_TARGET")
    previous = None
    delivery = {}
    while not stop.is_set():
        now = datetime.now(BEIJING)
        delivery = scheduled_delivery.tick(now, stop.is_set, delivery)
        if stop.is_set():
            return
        if destination:
            previous = check_briefings(now, destination, previous)
            if stop.is_set():
                return
            now = datetime.now(BEIJING)

        current = due_slot(now)
        if current != slot:
            slot = current
            upcoming = slot + timedelta(days=1)
            next_attempt = now
            delays = iter(_RETRY_MINUTES)

        if next_attempt is not None and now >= next_attempt:
            try:
                day = latest_close(slot)
                if stop.is_set():
                    return
                failed = run(day) is False
            except Exception:
                logger.exception("%s 归档失败", slot)
                failed = True
            now = datetime.now(BEIJING)
            next_attempt = None
            if failed:
                delay = next(delays, None)
                if delay is not None:
                    retry = now + timedelta(minutes=delay)
                    if retry < upcoming:
                        next_attempt = retry
                        logger.warning("%s 归档将在 %s 重试", slot, retry.isoformat())
                else:
                    logger.error("%s 归档重试已耗尽，请检查日志并按需手动补录", slot)
            if next_attempt is None:
                logger.info("下次归档 %s", upcoming.isoformat())
        else:
            now = datetime.now(BEIJING)

        # Keep receipt checks running during backoff. Event.wait wakes on shutdown.
        wake = next_attempt or upcoming
        stop.wait(min(60, max(0, (wake - now).total_seconds())))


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
        except Exception:
            logger.exception("归档调度异常，释放锁后重新启动")
        if not stop.is_set():
            stop.wait(15)


@asynccontextmanager
async def lifespan(app):
    stop = Event()
    if os.getenv("TRADERBRIDGE_DAILY_ARCHIVE", "1") == "0":
        yield stop
        return
    worker = Thread(target=supervise, args=(stop,), name="daily-archive", daemon=True)
    worker.start()
    try:
        yield stop
    finally:
        stop.set()
        await asyncio.to_thread(worker.join)
