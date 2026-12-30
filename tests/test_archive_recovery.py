"""Exercise the archive loop with a controlled clock, no external data or sleep."""
from datetime import datetime, timedelta
from threading import Event
from unittest.mock import Mock

from api import archive_scheduler as job


def drive(monkeypatch, run, *, start="2026-12-15T06:30", minutes=30):
    clock = datetime.fromisoformat(start).replace(tzinfo=job.BEIJING)
    deadline = clock + timedelta(minutes=minutes)
    stop = Event()
    attempts = []

    class Clock:
        @staticmethod
        def now(zone):
            return clock.astimezone(zone)

    def wait(seconds):
        nonlocal clock
        assert 0 < seconds <= 60
        clock += timedelta(seconds=seconds)
        if clock >= deadline:
            stop.set()

    def record(day):
        attempts.append((clock.strftime("%H:%M:%S"), day.isoformat()))
        return run(day)

    monkeypatch.setattr(job, "datetime", Clock)
    monkeypatch.setattr(job, "run", record)
    monkeypatch.setattr(stop, "wait", wait)
    job.schedule(stop)
    return attempts


def test_transient_error_retries_once_then_keeps_auditing(monkeypatch):
    audit = Mock(return_value={})
    monkeypatch.setenv("TRADERBRIDGE_BRIEFING_AUDIT_TARGET", "local")
    monkeypatch.setattr(job, "check_briefings", audit)
    run = Mock(side_effect=[OSError("temporary"), None])
    assert drive(monkeypatch, run, minutes=5) == [
        ("06:30:00", "2026-12-14"), ("06:31:00", "2026-12-14"),
    ]
    assert audit.call_count == 5


def test_retries_back_off_and_stop_after_the_last_attempt(monkeypatch):
    attempts = drive(monkeypatch, Mock(side_effect=RuntimeError("offline")), minutes=90)
    assert [t for t, _ in attempts] == ["06:30:00", "06:31:00", "06:36:00", "06:51:00"]


def test_new_slot_supersedes_pending_retry(monkeypatch):
    run = Mock(side_effect=[OSError("offline"), None])
    assert drive(monkeypatch, run, start="2026-12-15T06:29:45", minutes=4) == [
        ("06:29:45", "2026-12-11"), ("06:30:00", "2026-12-14"),
    ]


def test_stop_during_audit_does_not_start_an_archive(monkeypatch):
    stop = Event()
    monkeypatch.setenv("TRADERBRIDGE_BRIEFING_AUDIT_TARGET", "local")
    monkeypatch.setattr(job, "check_briefings", lambda *args: stop.set())
    run = Mock()
    monkeypatch.setattr(job, "run", run)
    job.schedule(stop)
    run.assert_not_called()


def test_supervisor_releases_lock_and_restarts_after_unexpected_error(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    monkeypatch.setenv("TRADERBRIDGE_DB", str(path))
    stop = Event()
    waits = []

    def wait(seconds):
        waits.append(seconds)
        if len(waits) > 1:
            stop.set()

    monkeypatch.setattr(stop, "wait", wait)
    loop = Mock(side_effect=[RuntimeError("unexpected"), None])

    def schedule(event):
        if loop.call_count:
            event.set()
        loop(event)

    monkeypatch.setattr(job, "schedule", schedule)
    job.supervise(stop)
    assert loop.call_count == 2
    assert waits == [15]
    assert not path.exists()


def test_valuation_failure_retries_without_replacing_completed_archive(monkeypatch, tmp_path):
    from data.cache import CacheManager

    path = tmp_path / "existing.db"
    cache = CacheManager(path)
    day = "2026-12-14"
    try:
        assert cache.save_archive(day, [], {}, {}, {"marker": "original"})
    finally:
        cache.close()
    monkeypatch.setenv("TRADERBRIDGE_DB", str(path))
    monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", "test-only")
    monkeypatch.setattr(job, "book_path", lambda: path)
    monkeypatch.setattr(job, "get_config", lambda: {})
    valuation = Mock(side_effect=[OSError("busy"), False])
    monkeypatch.setattr(job, "archive_close", valuation)
    attempts = drive(monkeypatch, job.run, minutes=10)
    assert len(attempts) == valuation.call_count == 2
    cache = CacheManager(path)
    try:
        assert "original" in cache.conn.execute("SELECT payload FROM market_state_history").fetchone()[0]
    finally:
        cache.close()
