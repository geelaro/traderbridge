"""One OS-triggered run with bounded catch-up. No background service."""
from contextlib import closing
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
import time

import httpx

from api.schemas.briefings import SGT
from briefing_sync.source import Rejected, check


def due(now, times):
    check(isinstance(times, list) and len(times) == 2
          and all(isinstance(t, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t) for t in times)
          and times[0] < times[1], "invalid_pull_times")
    local = now.astimezone(SGT)
    clock = local.strftime("%H:%M")
    day = local.date()
    if clock < times[0]:
        day -= timedelta(days=1)
    slots = ("08:00",) if times[0] <= clock < times[1] else ("08:00", "14:00")
    return {(day.isoformat(), slot) for slot in slots}


def run(path, apply, remote, sync):
    config = json.loads(path.read_text("utf-8"))
    check(config.get("schedule_enabled") is True, "schedule_disabled")
    if apply:
        check(config.get("allow_import") is True and config.get("schedule_verified") is True,
              "schedule_not_authorized")
    directory = os.getenv("CREDENTIALS_DIRECTORY")
    if directory:
        for name in ("BRIEFING_OWNER_PASSWORD", "BRIEFING_GITHUB_TOKEN"):
            secret = Path(directory) / name
            if secret.is_file():
                os.environ[name] = secret.read_text("utf-8").rstrip("\r\n")

    target = Path(config["database"])
    lock = target.with_name(target.name + ".schedule.lock")
    check(target.is_absolute() and not lock.is_symlink(), "invalid_target")
    # Cross-process OS locks released on exit, even after a crash.
    with closing(sqlite3.connect(lock, timeout=0)) as guard:
        try:
            guard.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc):
                raise Rejected("already_running") from None
            raise
        for delay in (0, 300, 900):
            if delay:
                print("retry_in_seconds", delay, flush=True)
                time.sleep(delay)
            check(json.loads(path.read_text("utf-8")) == config, "schedule_changed")
            expected = due(datetime.now(SGT), config.get("pull_times", ["09:00", "15:00"]))
            latest = {}

            def observe(name, status, state):
                match = re.fullmatch(r"briefings/([0-9-]+)/(0800|1400)-v\d+.json", name)
                if match:
                    day, slot = match.groups()
                    latest[day, slot[:2] + ":" + slot[2:]] = (
                        status in ("archived", "duplicate") and state.get("mapped") is True)

            try:
                result = sync(path, apply, remote, observe=observe, scheduled_config=config)
            except (httpx.TransportError, Rejected) as exc:
                if isinstance(exc, Rejected) and str(exc) not in ("github_unavailable", "empty_source"):
                    raise
                print("source_unavailable")
                result = 2
            if not apply:
                print("preflight_only")
                return result
            missing = expected - {key for key, verified in latest.items() if verified}
            if not missing and result != 2:
                print("due_verified" if not result else "due_verified_other_issues")
                return result
            for day, slot in sorted(missing):
                print(day, slot, "due_unconfirmed")
        return result or 1
