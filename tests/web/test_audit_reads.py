"""Bounded dashboard reads against real SQLite, including concurrent commits."""
import json
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest

from api.services.audit import build_alert_history, build_kill_switch_status
from api.services.decision_summary import _operational_state
from data.cache import CacheManager


@contextmanager
def reads(cache):
    statements = []
    cache.conn.set_trace_callback(statements.append)
    try:
        yield statements
    finally:
        cache.conn.set_trace_callback(None)
    statements[:] = [q for q in statements if q.lstrip().upper().startswith(("WITH", "SELECT"))]


def test_risk_summary_reads_one_consistent_set_of_keys(temp_cache):
    temp_cache.save_risk_state_many({"date": date.today().isoformat(), "trading_paused": "True",
                                     "pause_reason": "legacy", "kill_switch:active": "0"})
    with reads(temp_cache) as statements:
        assert _operational_state(temp_cache, date.today()) == (None, True, "legacy")
    assert len(statements) == 1
    temp_cache.save_risk_state_many({"kill_switch:state": "bad-json", "kill_switch:active": "1",
                                     "kill_switch:reason": "manual"})
    assert _operational_state(temp_cache, date.today())[2] == "Kill Switch: manual"


@pytest.mark.parametrize("kind,total", [(None, 100), ("risk_light", 50)])
def test_alert_page_decodes_only_displayed_rows_with_full_counts(temp_cache, kind, total):
    base = datetime.now() - timedelta(days=2)
    for i in range(100):
        temp_cache.record_alert("risk_light" if i % 2 else "vix_spike", {"i": i},
                                ts=(base + timedelta(days=i // 50)).isoformat())
    with patch.object(json, "loads", wraps=json.loads) as decode:
        page = build_alert_history(temp_cache, 7, kind, 3)
    assert decode.call_count == 3
    assert page["total"] == total
    assert page["by_type"]["risk_light"] == 50
    assert list(page["by_day"].values()) == [total // 2, total // 2]
    assert [r["payload"]["i"] for r in page["items"]] == ([99, 97, 95] if kind else [99, 98, 97])


def test_kill_history_bounded_across_types_and_tied_times(temp_cache):
    ts = datetime.now().isoformat(timespec="seconds")
    for i in range(50):
        temp_cache.record_alert("kill_switch" if i % 2 else "kill_switch_reset", {"i": i}, ts)
        temp_cache.record_alert("other", {"i": i}, ts)
    with patch.object(json, "loads", wraps=json.loads) as decode, reads(temp_cache) as statements:
        result = build_kill_switch_status(temp_cache)
    assert [row["payload"]["i"] for row in result["history"]] == list(range(49, 29, -1))
    assert decode.call_count == 20
    assert len(statements) == 2


@pytest.mark.parametrize("view", ["alerts", "switch"])
def test_status_and_details_use_same_snapshot_during_wal_commit(temp_cache, view):
    temp_cache.record_alert("kill_switch_reset", {"i": 1})
    writer = CacheManager(temp_cache.db_path)
    writer.init_schema()
    published = []

    def commit_between_reads(sql):
        if not published and sql.lstrip().startswith("SELECT ts, alert_type, payload"):
            with writer.write_transaction():
                writer.save_risk_state("kill_switch:state", '{"active":true}')
                writer.record_alert("kill_switch", {"i": 2})
            published.append(True)

    def read():
        if view == "alerts":
            page = build_alert_history(temp_cache, 30, None, 20)
            return page["total"], [item["payload"]["i"] for item in page["items"]]
        result = build_kill_switch_status(temp_cache)
        return result["active"], [item["payload"]["i"] for item in result["history"]]

    temp_cache.conn.set_trace_callback(commit_between_reads)
    try:
        assert read() == (1 if view == "alerts" else False, [1])
        assert published
    finally:
        temp_cache.conn.set_trace_callback(None)
        writer.close()
    assert not temp_cache.conn.in_transaction
    assert read() == (2 if view == "alerts" else True, [2, 1])


def test_alert_read_preserves_pending_batch_and_corrupt_payload(temp_cache):
    temp_cache.enable_batch()
    temp_cache.conn.execute(
        "INSERT INTO alert_history(ts, alert_type, payload) VALUES(?,?,?)",
        (datetime.now().isoformat(), "risk_light", "broken"),
    )
    page = build_alert_history(temp_cache, 30, None, 1)
    assert page["items"][0]["payload"] == {"_raw": "broken"}
    assert temp_cache.conn.in_transaction
    temp_cache.conn.rollback()
    temp_cache.commit_batch()
    assert build_alert_history(temp_cache, 30, None, 1)["total"] == 0


def test_query_failure_releases_own_snapshot(temp_cache):
    import sqlite3

    temp_cache.init_schema()
    with pytest.raises(sqlite3.Error):
        temp_cache.alert_page(3, None, "invalid")
    assert not temp_cache.conn.in_transaction
    temp_cache.record_alert("risk_light", {})
    assert build_alert_history(temp_cache, 3, None, 1)["total"] == 1


def test_operations_counts_use_all_recent_events_and_one_snapshot(temp_cache):
    from api.services.operations import build_operations

    with temp_cache.write_transaction():
        temp_cache.conn.execute(
            "INSERT INTO ops_log(ts, event) VALUES(datetime('now','localtime','-2 days'), 'risk_reject')"
        )
        for i in range(60):
            temp_cache.log_ops(("risk_reject", "gate_reject", "started")[i % 3], detail=str(i))
    with reads(temp_cache) as statements:
        overview = build_operations({}, date.today(), None, temp_cache, days=7)
    assert len([q for q in statements if "FROM ops_log" in q]) == 2
    assert len(overview["ops"]) == 50
    assert overview["ops"][0]["detail"] == "59"
    assert overview["total_24h"] == 60
    assert overview["reject_24h"] == 40


def test_switch_query_work_does_not_grow_with_unrelated_alerts(temp_cache):
    stamp = datetime.now().isoformat()
    temp_cache.record_alert("kill_switch", {"reason": "manual"}, stamp)

    def query_steps():
        steps = 0

        def progress():
            nonlocal steps
            steps += 1
            return 0

        temp_cache.conn.set_progress_handler(progress, 100)
        try:
            status = build_kill_switch_status(temp_cache)
            assert len(status["history"]) == 1
        finally:
            temp_cache.conn.set_progress_handler(None, 0)
        return steps

    before = query_steps()
    with temp_cache.conn as db:
        db.executemany("INSERT INTO alert_history(ts,alert_type,payload) VALUES(?, 'other', '{}')",
                       [(stamp,)] * 5000)
    # Allow small differences between SQLite builds, but no scan of all 5,000 rows.
    assert query_steps() <= before + 10


def test_signal_history_filters_before_decoding_and_counts_beyond_page(temp_cache):
    from api.services.audit import build_signal_history

    today = date.today().isoformat()
    previous = (date.today() - timedelta(days=1)).isoformat()
    with temp_cache.write_transaction():
        for i in range(50):
            temp_cache.save_signal(today, f"SKIP{i}", "other", previous, 1, 90, 2, '{"unused":1}')
        temp_cache.save_signal(today, "AAA", "keep", previous, 1, 110, 3, '{"_action":"open_long","n":2}')
        temp_cache.save_signal(previous, "AAA", "keep", previous, 1, 100, 2, '{"_action":"open_long","n":1}')
        temp_cache.save_signal(previous, "BBB", "keep", previous, -1, 120, 4, '{"_action":"close_long"}')
        temp_cache.save_signal(previous, "CCC", "keep", previous, 1, 120, 4, "broken")
    with patch.object(json, "loads", wraps=json.loads) as decode, reads(temp_cache) as statements:
        page = build_signal_history(temp_cache, 7, None, "keep", None, True, limit=1)
    assert len(statements) == 1
    assert "strategy" in statements[0].split("WHERE")[1] and "'keep'" in statements[0]
    assert decode.call_count == 4
    assert page["event_count"] == page["symbol_count"] == 3
    assert page["open_count"] == page["close_count"] == 1
    assert len(page["items"]) == 1
    latest = page["items"][0]
    assert latest["symbol"] == "AAA" and latest["price"] == 110
    assert latest["confirmations"] == 2 and latest["indicators"]["n"] == 2
    assert latest["first_seen"] == previous
    legacy = build_signal_history(temp_cache, 7, "ccc", "keep", "legacy_buy", True, limit=2)
    assert legacy["items"][0]["indicators"] == {}
