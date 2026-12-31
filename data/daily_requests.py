"""Coordinate overlapping reads and writes for one provider's daily cache."""
from concurrent.futures import Future
from threading import Condition, Lock


class _Read:
    def __init__(self, window, registry_lock):
        self.window = window
        self.task = Future()
        self.finished = Condition(registry_lock)
        self.copy_lock = Lock()


class DailyRequests:
    """Share identical reads. Recheck coverage after a different range finishes."""

    def __init__(self):
        self._lock = Lock()
        self._active = {}

    def run(self, symbol, window, load):
        with self._lock:
            current = self._active.get(symbol)
            while current is not None and current.window != window:
                # A different range needs the committed cache, not this result.
                current.finished.wait()
                current = self._active.get(symbol)
            owner = current is None
            if owner:
                current = self._active[symbol] = _Read(window, self._lock)

        if owner:
            try:
                current.task.set_result(load())
            except BaseException as exc:
                current.task.set_exception(exc)
                raise
            finally:
                with self._lock:
                    del self._active[symbol]
                    current.finished.notify_all()

        frame = current.task.result()
        # pandas copies of one shared frame need serialization. Never hold the
        # registry lock while copying, so unrelated symbols can progress.
        with current.copy_lock:
            return frame.copy()
