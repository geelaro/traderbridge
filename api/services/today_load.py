"""Share overlapping reads and reuse pure calculations on verified daily bars."""
from asyncio import CancelledError
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import contextmanager
from copy import deepcopy
from datetime import date
from itertools import count
import logging
from threading import Lock, local
from time import monotonic

from strategy.actions import ReplayCache, frame_digest
from api.services.today_store import TodayStore

logger = logging.getLogger("uvicorn.error")


class _History:
    def __init__(self, provider, config):
        self.provider = provider
        self.config = config
        self.store = getattr(provider, "today_store", None)
        self.loaded = set()
        self.replay = ReplayCache()
        self.results = {}
        self.generations = count()
        self.latest = {}
        self.section_locks = {}
        self.lock = Lock()


_histories = OrderedDict()


def _history(provider, config):
    # Called under _lock. Retain the source so ids cannot be recycled.
    key = (id(provider), config)
    if key not in _histories:
        _histories[key] = _History(provider, config)
        if len(_histories) > 3:
            _histories.popitem(last=False)
    _histories.move_to_end(key)
    return _histories[key]


class TodayLoad:
    def __init__(self, provider, day, history):
        self.source = provider
        self.day = day
        self.history = history
        self.generation = next(history.generations)
        self._tracking = local()
        self._lock = Lock()
        self._work = {}
        self._dependencies = {}
        self.started = monotonic()
        self.users = 0
        self.sections = set()
        self._warmup_stop = None

    def stopping(self):
        return self._warmup_stop is not None and self._warmup_stop.is_set()

    def _check_running(self):
        # A shared refresh must finish for any interactive readers. Use
        # CancelledError so price-error handlers cannot turn a stop into a gap.
        if self._warmup_stop is not None:
            with _lock:
                if self.users == 1 and self.stopping():
                    raise CancelledError

    def once(self, key, compute):
        self._check_running()
        # The first caller does the work outside the lock. Other sections can
        # load unrelated symbols concurrently, including during a slow fetch.
        with self._lock:
            task = self._work.get(key)
            owner = task is None
            if owner:
                task = self._work[key] = Future()
        if owner:
            try:
                task.set_result(compute())
            except BaseException as exc:
                task.set_exception(exc)
                raise
        return task.result()

    def _read(self, symbol, start, end):
        return self.once((symbol, start, end),
                         lambda: self.source.get_daily(symbol, start=start, end=end))

    def _dependency(self, key, frame):
        # Called under self._lock. A private snapshot may be shared by the
        # section caches, but must never be exposed to strategy callbacks.
        if key not in self._dependencies:
            self._dependencies[key] = frame.copy()
        return self._dependencies[key]

    def get_daily(self, symbol, start, end):
        key = (symbol, start, end)
        deps = getattr(self._tracking, "frames", None)
        if deps is not None:
            deps[key] = None  # a caught fetch failure must prevent caching
        frame = self._read(*key)
        with self._lock:
            if deps is not None and frame is not None and not frame.empty:
                deps[key] = self._dependency(key, frame)
            return frame.copy() if frame is not None else None

    def signals(self, config, compute):
        expected = sum(
            1 if isinstance(item.get("active"), list) else
            int(bool(item.get("active"))) + len(item.get("monitor", []))
            for item in config.get("watchlist", [])
        )
        return self.calculated(
            "signals", lambda: compute(config, self.day, self),
            lambda result: result["scan_count"] == expected and not (
                result["errors"] or result["missing_symbols"] or result["alerts_unavailable"]
            ),
        )

    def calculated(self, name, compute, complete):
        return self.once(name, lambda: self._calculate(name, compute, complete))

    def _calculate(self, name, compute, complete):
        # Each section runs synchronously on its own request thread. Record
        # actual ranges, including the extra SPY history for breakout rules.
        store = self.history.store
        persistent = isinstance(store, TodayStore) and self.day == date.today()
        with self.history.lock:
            section_lock = self.history.section_locks.setdefault(name, Lock())
        with section_lock:
            self.history.latest[name] = max(self.generation, self.history.latest.get(name, -1))
            if persistent and name not in self.history.loaded:
                self.history.loaded.add(name)
                restored = store.read(name, self.history.config, self.history.replay)
                if restored:
                    self.history.results[name] = restored
            previous = self.history.results.get(name)
        if previous and previous[0] == self.day:
            verified = {}
            for key, old in previous[1].items():
                try:
                    current = self._read(*key)
                except Exception:
                    break  # normal computation handles partial availability
                if current is None:
                    break
                if isinstance(old, str):
                    if frame_digest(current) != old:
                        break
                    with self._lock:
                        verified[key] = self._dependency(key, current)
                elif not old.equals(current):
                    break
            else:
                if verified:
                    with section_lock:
                        if self.history.latest[name] == self.generation:
                            self.history.results[name] = (self.day, verified, previous[2])
                    logger.info("Today restored %s from disk, verified %d ranges", name, len(verified))
                return deepcopy(previous[2])

        frames = self._tracking.frames = {}
        try:
            value = compute()
        finally:
            del self._tracking.frames
        self._check_running()
        if frames and all(f is not None for f in frames.values()) and complete(value):
            # A refresh that finished late may answer its caller, but must not
            # overwrite a newer in-memory result or its atomic disk checkpoint.
            with section_lock:
                if self.history.latest[name] == self.generation:
                    self.history.results[name] = (self.day, frames, deepcopy(value))
                    if persistent:
                        store.write(name, self.history.config, self.day, frames, value, self.history.replay)
        return value


_active = {}
_lock = Lock()


def discard_history(provider):
    """Release only the retiring provider's verified frames and replay data."""
    with _lock:
        for key, history in list(_histories.items()):
            if history.provider is provider:
                del _histories[key]


@contextmanager
def today_load(section, config, day, provider, *, stop=None):
    # Only join different sections launched together. A repeat of the same
    # section starts a new load even when a preceding refresh is still running.
    key = (id(provider), day, repr(config))
    with _lock:
        load = _active.get(key)
        if load is None or load.stopping() or section in load.sections or monotonic() - load.started > 2:
            load = _active[key] = TodayLoad(provider, day, _history(provider, key[2]))
        if section == "warmup":
            load._warmup_stop = stop
        load.sections.add(section)
        load.users += 1
    try:
        yield load
    finally:
        with _lock:
            if section == "warmup":
                load._warmup_stop = None
            load.users -= 1
            if load.users == 0 and _active.get(key) is load:
                del _active[key]
