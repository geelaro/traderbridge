"""One shared scheduled pass with bounded catch-up."""
from contextlib import nullcontext
from datetime import datetime, timedelta

from pathlib import Path
import re
import time

import requests

from api.schemas.briefings import SGT
from briefing_sync.runtime import Rejected, check, exclusive, read_config, may_write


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


def run(path, apply, remote, sync, *, stop=None, backend_config=None, on_missing=None):
    config = read_config(path)
    check(config.get("schedule_enabled") is True, "schedule_disabled")
    backend = backend_config is not None
    check(config.get("schedule_mode") == ("backend" if backend else "os"), "wrong_schedule_mode")
    if backend:
        check(config == backend_config and stop is not None, "schedule_changed")
    stopped = stop.is_set if stop is not None else lambda: False
    emit = print if not backend else lambda *args, **kwargs: None
    if apply:
        check(may_write(config) and config.get("schedule_verified") is True,
              "schedule_not_authorized")
    target = Path(config["database"])
    leadership = nullcontext() if backend else exclusive(target, ".briefing-worker.lock")
    # Dashboard jobs already hold the worker lock. Let the owner sync manually
    # during backoff, but keep every receiver pass exclusive. File jobs retain
    # their existing full-run lock for CLI coordination.
    managed = backend and callable(path)
    with leadership, (nullcontext() if managed else exclusive(target)):
        for delay in (0, 300, 900):
            if delay:
                emit("retry_in_seconds", delay, flush=True)
                if stop is None:
                    time.sleep(delay)
                else:
                    # Stop promptly when the owner disables or revises the job.
                    for _ in range(delay // 5):
                        if stop.wait(5):
                            break
                        check(read_config(path) == config, "schedule_changed")
            check(not stopped(), "stopped")
            check(read_config(path) == config, "schedule_changed")
            expected = due(datetime.now(SGT), config.get("pull_times", ["09:00", "15:00"]))
            tiers = {root for root, flag in (("briefings", "allow_import"), ("archive", "allow_archive"))
                     if config.get(flag) is True}
            expected = {(root, day, slot) for root in tiers for day, slot in expected}
            latest = {}

            def observe(name, status, state):
                match = re.fullmatch(r"(briefings|archive)/([0-9-]+)/(0800|1400)(?:-capture)?-v\d+.json", name)
                if match:
                    root, day, slot = match.groups()
                    latest[root, day, slot[:2] + ":" + slot[2:]] = (
                        status in ("archived", "archived_unverified", "duplicate") and state.get("mapped") is True)

            try:
                with exclusive(target) if managed else nullcontext():
                    result = sync(path, apply, remote, observe=observe, scheduled_config=config,
                                  stopped=stopped, quiet=backend)
            except (requests.RequestException, Rejected) as exc:
                if isinstance(exc, Rejected) and str(exc) not in ("github_unavailable", "empty_source"):
                    raise
                emit("source_unavailable")
                result = 2
            if not apply:
                emit("preflight_only")
                return result
            missing = expected - {key for key, verified in latest.items() if verified}
            if on_missing is not None:
                on_missing(missing)
            if not missing and result != 2:
                emit("due_verified" if not result else "due_verified_other_issues")
                return result
            for root, day, slot in sorted(missing):
                emit(root, day, slot, "due_unconfirmed")
        return result or 1
