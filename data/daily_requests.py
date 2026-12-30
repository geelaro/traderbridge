"""Coordinate overlapping reads and writes for one provider's daily cache."""
from concurrent.futures import Future
from threading import Condition


class DailyRequests:
    """Share identical reads. Recheck coverage after a different range finishes."""

    def __init__(self):
        self._changed = Condition()
        self._active = {}

    def run(self, symbol, window, load):
        with self._changed:
            while symbol in self._active and self._active[symbol][0] != window:
                self._changed.wait()
            owner = symbol not in self._active
            if owner:
                task = Future()
                self._active[symbol] = (window, task)
            else:
                task = self._active[symbol][1]

        if owner:
            try:
                task.set_result(load())
            except BaseException as exc:
                task.set_exception(exc)
                raise
            finally:
                with self._changed:
                    del self._active[symbol]
                    self._changed.notify_all()
        # The published frame stays private, including from the first caller.
        return task.result().copy()
