"""Optional owner-authorized receiver. Independent of trading and daily archives."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import json
import logging
import os
from pathlib import Path
from threading import Event, Thread

from api.schemas.briefings import SGT
from data.cache import default_db_path

logger = logging.getLogger("briefing_sync")


def upcoming(now, times):
    points = []
    for clock in times:
        hour, minute = map(int, clock.split(":"))
        point = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        points.append(point if point > now else point + timedelta(days=1))
    return min(points)


def load_enabled(path, target):
    config = json.loads(path.read_text("utf-8"))
    if (config.get("schedule_mode") != "backend"
            or any(config.get(k) is not True for k in (
                "schedule_enabled", "schedule_verified", "allow_import"))
            or Path(config["database"]) != target):
        logger.warning("briefing_sync disabled_or_target_mismatch")
        return None
    return config


def supervise(path, stop):
    # Delay client imports until the owner opts in.
    try:
        import httpx
        from briefing_sync import receiver, schedule
        from briefing_sync.runtime import Rejected, exclusive
    except ImportError:
        logger.error("briefing_sync missing_dependencies")
        return

    target = default_db_path()
    while not stop.is_set():
        try:
            if not load_enabled(path, target):
                return
            with exclusive(target, ".briefing-worker.lock"):
                last = None
                while not stop.is_set():
                    config = load_enabled(path, target)
                    if not config:
                        return
                    times = config.get("pull_times", ["09:00", "15:00"])
                    now = datetime.now(SGT)
                    slot = schedule.due(now, times)
                    next_run = upcoming(now, times)
                    if slot != last:
                        try:
                            with httpx.Client(trust_env=False, timeout=10) as remote:
                                code = schedule.run(path, True, remote, receiver.sync,
                                                    stop=stop, backend_config=config)
                        except Rejected as exc:
                            if str(exc) == "already_running":
                                stop.wait(15)
                                continue
                            if stop.is_set():
                                return
                            code = 2
                        except Exception:
                            code = 2
                        last = slot
                        log = logger.warning if code else logger.info
                        log("briefing_sync result=%d next=%s", code, next_run.isoformat())
                    stop.wait(max(0, min(60, (next_run - datetime.now(SGT)).total_seconds())))
        except Rejected as exc:
            if str(exc) == "already_running":
                stop.wait(15)
                continue
            logger.error("briefing_sync lock_unavailable")
            return
        except Exception:
            logger.error("briefing_sync configuration_or_storage_error")
            return


def managed_worker(stop):
    from api.services import briefing_settings as service
    from briefing_sync.runtime import Rejected, exclusive

    target = default_db_path()
    try:
        with exclusive(target, ".briefing-worker.lock"):
            last = None
            while not stop.is_set():
                state = service.vault.load(target)
                config = state.get("config", {})
                if not config.get("schedule_enabled") or not config.get("schedule_verified"):
                    return
                slot = (config["revision"], service.schedule.due(datetime.now(SGT), config["pull_times"]))
                if slot != last:
                    service.run(target, state, state["owner"], stop)
                    last = slot
                stop.wait(10)
    except Rejected:
        return


async def managed_loop(stop):
    from api.services import briefing_vault
    while not stop.is_set():
        try:
            if briefing_vault.location(default_db_path()).exists():
                await asyncio.to_thread(managed_worker, stop)
        except Exception:
            logger.warning("briefing_sync settings_unavailable")
        await asyncio.sleep(10)


@asynccontextmanager
async def lifespan(app):
    value = os.getenv("TRADERBRIDGE_BRIEFING_SYNC_CONFIG")
    if not value and os.name == "nt":
        stop = Event()
        task = asyncio.create_task(managed_loop(stop))
        try:
            yield
        finally:
            stop.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return
    if not value or not Path(value).is_absolute():
        yield
        return
    stop = Event()
    worker = Thread(target=supervise, args=(Path(value), stop), name="briefing-sync", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        await asyncio.to_thread(worker.join, 2)
