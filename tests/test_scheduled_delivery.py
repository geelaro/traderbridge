"""No real transport, user settings, or account records."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import io
import json
import sqlite3
from threading import Barrier, Event

import pytest

from api import archive_scheduler
from api.services import scheduled_delivery as auto
from data import briefings, risk_delivery
from scripts import risk_receipt
from tests.test_briefing_delivery import save, DAY

TARGET = "oc_example"
DEST = auto.feishu.archive_alias(TARGET)
CLOSE = "2026-01-02"


@pytest.fixture
def worker(monkeypatch, tmp_path):
    path = tmp_path / "local.db"
    monkeypatch.setenv("TRADERBRIDGE_DB", str(path))
    monkeypatch.setenv("TRADERBRIDGE_FEISHU_AUTO", "briefings")
    monkeypatch.setenv("TRADERBRIDGE_FEISHU_AUTO_TARGET", DEST)
    monkeypatch.delenv("TRADERBRIDGE_SANDBOX", raising=False)
    monkeypatch.setattr(auto, "ROOT", tmp_path)
    monkeypatch.setattr(risk_receipt, "ROOT", tmp_path)
    monkeypatch.setenv("FEISHU_CHAT_ID", TARGET)
    monkeypatch.setenv("FEISHU_APP_ID", "app")
    monkeypatch.setenv("FEISHU_APP_SECRET", "secret")
    monkeypatch.setattr(auto.feishu.requests, "post", lambda *a, **kw: pytest.fail("network"))
    monkeypatch.setattr(auto.feishu, "app_token", lambda *_: "token")
    sent = []

    def send(target, token, text, key):
        assert (target, token) == (TARGET, "token")
        sent.append((text, key))
        return f"receipt-{len(sent)}"

    monkeypatch.setattr(auto.feishu, "send_app", send)
    save(path)
    save(path, slot="14:00", edition="noon")
    return path, sent


def tick(hour=8):
    now = datetime.fromisoformat(f"{DAY}T{hour:02}:00:00+08:00")
    return auto.tick(now.astimezone(timezone.utc), lambda: False, {})


def market(path, level="red", day=CLOSE):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS market_state_history(scan_date TEXT PRIMARY KEY,payload TEXT)")
        db.execute("INSERT OR REPLACE INTO market_state_history VALUES (?,?)",
                   (day, json.dumps(dict(target_date=day, level=level, reasons=["sensitive"]))))


def test_scheduled_pair_and_restart(worker):
    path, sent = worker
    assert tick(7)["briefings"] == "early"
    assert tick(14)["briefings"] == "morning_unconfirmed"
    assert tick()["briefings"] == "delivered"
    assert tick(13)["briefings"] == "already_delivered"
    assert tick(14)["briefings"] == "delivered"
    assert tick(23)["briefings"] == "already_delivered"
    assert not briefings.audit_delivery_day(path, DEST, DAY)["issues"]
    assert sent == [(f"private content {v}", f"pios/{DEST}/{DAY}/{slot}/1")
                    for slot, v in [("08:00", "v1"), ("14:00", "noon")]]


def test_morning_correction_blocks_noon(worker):
    path, sent = worker
    tick()
    save(path, edition="correction")
    assert tick()["briefings"] == "already_delivered"
    assert tick(14)["briefings"] == "baseline_mismatch"
    assert len(sent) == 1


def test_config_and_sandbox_block_before_auth(worker, monkeypatch):
    monkeypatch.setattr(auto.feishu, "app_token", lambda *_: pytest.fail("must not authenticate"))
    monkeypatch.setenv("TRADERBRIDGE_SANDBOX", "1")
    assert not tick()
    monkeypatch.delenv("TRADERBRIDGE_SANDBOX")
    monkeypatch.setenv("FEISHU_CHAT_ID", "oc_other")
    assert tick() == {"config":"blocked"}
    monkeypatch.delenv("TRADERBRIDGE_FEISHU_AUTO")
    assert not tick()


def test_unknown_and_verified_retry(worker, monkeypatch):
    path, sent = worker
    with monkeypatch.context() as m:
        m.setattr(auto.feishu, "send_app", lambda *_: (_ for _ in ()).throw(TimeoutError()))
        assert tick()["briefings"] == "check_receipt"
    assert tick()["briefings"] == "unknown"
    assert tick(14)["briefings"] == "morning_unconfirmed"
    briefings.resolve_delivery(path, 1, "not_delivered", "checked")
    assert tick()["briefings"] == "delivered"
    assert len(sent) == 1


def test_parallel_claims(worker, monkeypatch):
    barrier = Barrier(2)
    def token(*args):
        barrier.wait(timeout=5)
        return "token"
    monkeypatch.setattr(auto.feishu, "app_token", token)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(tick, [8, 8]))
    assert len(worker[1]) == 1
    assert sum(r["briefings"] == "delivered" for r in results) == 1


def test_daily_red_only_and_receipt_recovery(worker, monkeypatch, capsys):
    path, sent = worker
    monkeypatch.setenv("TRADERBRIDGE_FEISHU_AUTO", "risk")
    market(path, day="2025-12-31")
    assert tick()["risk"] == "missing"
    market(path, "yellow")
    assert tick()["risk"] == "inactive"
    market(path)
    with monkeypatch.context() as m:
        m.setattr(auto.feishu, "send_app", lambda *_: (_ for _ in ()).throw(TimeoutError()))
        assert tick()["risk"] == "check_receipt"
    assert tick()["risk"] == "unknown"
    assert risk_receipt.main([]) == 0
    assert capsys.readouterr().out.strip() == DEST
    args = ["--db", str(path), "--day", CLOSE]
    assert risk_receipt.main(args) == 0
    assert json.loads(capsys.readouterr().out)["latest"]["status"] == "unknown"
    monkeypatch.setattr("sys.stdin", io.StringIO("verified-absent\n"))
    assert risk_receipt.main(args + ["--attempt", "1", "--result", "not_delivered"]) == 0
    assert tick()["risk"] == "delivered"
    assert tick()["risk"] == "delivered"
    assert len(sent) == 1 and "sensitive" not in sent[0][0] and CLOSE in sent[0][0]
    with pytest.raises(ValueError):
        risk_delivery.resolve(path, DEST, CLOSE, 1, "not_delivered", "again")


def test_scheduler_dispatches_both(worker, monkeypatch):
    path, sent = worker
    market(path)
    monkeypatch.setenv("TRADERBRIDGE_FEISHU_AUTO", "both")
    monkeypatch.delenv("TRADERBRIDGE_BRIEFING_AUDIT_TARGET", raising=False)
    class Clock:
        @staticmethod
        def now(zone):
            return datetime(2026, 1, 5, 8, tzinfo=zone)
    monkeypatch.setattr(archive_scheduler, "datetime", Clock)
    stop = Event()
    monkeypatch.setattr(archive_scheduler, "run", lambda *_: stop.set())
    monkeypatch.setattr(stop, "wait", lambda *_: stop.set())
    archive_scheduler.schedule(stop)
    assert len(sent) == 2


def test_auth_outage_and_stop_leave_no_reservation(worker, monkeypatch):
    path, sent = worker
    stop = Event()
    def auth(*_):
        stop.set()
        return "token"

    with monkeypatch.context() as m:
        m.setattr(auto.feishu, "app_token", lambda *_: (_ for _ in ()).throw(TimeoutError()))
        assert tick()["briefings"] == "check_receipt"
        m.setattr(auto.feishu, "app_token", auth)
        assert auto.tick(datetime.fromisoformat(DAY+"T08:00:00+08:00"), stop.is_set, {}) == {
            "briefings": "stopped"}
    assert not sent
    assert briefings.delivery_status(path, DEST, day=DAY)[0]["latest_attempt"] is None
    assert tick()["briefings"] == "delivered"


def test_risk_does_not_depend_on_briefing_availability(worker, monkeypatch):
    path, sent = worker
    market(path)
    monkeypatch.setenv("TRADERBRIDGE_FEISHU_AUTO", "both")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE research_briefings SET content='tampered'")
    assert tick() == {"briefings":"check_receipt", "risk":"delivered"}
    assert len(sent) == 1 and CLOSE in sent[0][0]


def test_risk_rechecks_archive_after_auth_and_claim_is_atomic(worker, monkeypatch):
    path, sent = worker
    market(path)
    monkeypatch.setenv("TRADERBRIDGE_FEISHU_AUTO", "risk")

    def changed(*_):
        market(path, "green")
        return "token"

    monkeypatch.setattr(auto.feishu, "app_token", changed)
    assert tick()["risk"] == "inactive"
    assert not sent
    market(path)
    barrier = Barrier(2)
    def auth(*_):
        barrier.wait(timeout=5)
        return "token"
    monkeypatch.setattr(auto.feishu, "app_token", auth)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(tick, [8, 8]))
    assert len(sent) == 1
    assert risk_delivery.status(path, DEST, CLOSE)["status"] == "delivered"


def test_late_arrival_and_slot_expiry(worker):
    path, sent = worker
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM research_briefings")
    assert tick()["briefings"] == "missing"
    save(path)
    assert tick(15)["briefings"] == "missing"
    assert not sent
    next_day = "2026-01-06"
    save(path, day=next_day)
    now = datetime.fromisoformat(next_day+"T09:10:00+08:00")
    assert auto.tick(now, lambda: False, {})["briefings"] == "delivered"
    assert len(sent) == 1 and next_day in sent[0][1]
