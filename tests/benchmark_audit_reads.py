"""Offline risk API measurements. Run with pipenv run python -m tests.benchmark_audit_reads."""
from contextlib import closing
from datetime import date, datetime, timedelta
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi import FastAPI
from fastapi.testclient import TestClient

from utils.bootstrap import setup_runtime

setup_runtime()

from api.dependencies import get_cache
from api.routes.risk import router
from api.services.audit import build_alert_history, build_kill_switch_status
from api.services.decision_summary import _operational_state
from data.cache import CacheManager
from data.source_health import source_health_report


def seed(cache, day):
    base = datetime.combine(day, datetime.min.time())

    def alerts():
        for i in range(20_000):
            if i % 401 == 0:
                kind = "kill_switch"
            elif i % 419 == 0:
                kind = "kill_switch_reset"
            else:
                kind = "risk_light" if i % 3 else "vix_spike"
            yield (base - timedelta(minutes=i)).isoformat(), kind, json.dumps({"i": i, "text": "x" * 400})

    def adapters():
        for i in range(12):
            for age in range(365):
                stamp = base - timedelta(days=age)
                yield (f"src{i}", stamp.date().isoformat(), 7, 1,
                       stamp.isoformat() if age > 5 else None, "error" if age > 5 else None)

    cache.init_schema()
    with cache.conn as db:
        db.executemany("INSERT INTO alert_history(ts,alert_type,payload) VALUES(?,?,?)", alerts())
        db.executemany("INSERT INTO source_health VALUES(?,?,?,?,?,?)", adapters())
    cache.save_risk_state_many({"date": day.isoformat(), "trading_paused": "True", "pause_reason": "manual"})


def measure(cache, name, read):
    statements = []
    cache.conn.set_trace_callback(statements.append)
    try:
        expected = read()
    finally:
        cache.conn.set_trace_callback(None)
    count = sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in statements)
    samples = []
    for _ in range(9):
        start = perf_counter()
        result = read()
        samples.append((perf_counter() - start) * 1000)
        assert result == expected
    print(f"{name:<23} {count:2} reads  {median(samples):8.3f} ms", flush=True)
    return expected


def benchmark(cache):
    day = date.today()
    seed(cache, day)
    alerts = measure(cache, "alerts", lambda: build_alert_history(cache, 30, None, 20))
    assert len(alerts["items"]) == 20 and alerts["total"] == 20_000
    measure(cache, "filtered", lambda: build_alert_history(cache, 30, "risk_light", 20))
    status = measure(cache, "switch", lambda: build_kill_switch_status(cache))
    assert len(status["history"]) == 20
    measure(cache, "operational state", lambda: _operational_state(cache, day))
    report = measure(cache, "source health", lambda: source_health_report(cache))
    assert len(report["sources"]) == 12

    # Exercise routing, validation and serialization without any real server or background tasks.
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_cache] = lambda: cache
    with TestClient(app) as client:
        def get(path):
            response = client.get("/api/v1/" + path)
            response.raise_for_status()
            return response.json()

        assert measure(cache, "GET history/alerts", lambda: get("history/alerts?limit=20")) == alerts
        assert measure(cache, "GET kill-switch/status", lambda: get("kill-switch/status")) == status


if __name__ == "__main__":
    with TemporaryDirectory() as root, closing(CacheManager(str(Path(root) / "audit.db"))) as cache:
        benchmark(cache)
