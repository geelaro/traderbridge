from contextlib import closing
import sqlite3

import pytest

from data import briefings as store


DAY = "2026-01-05"


def save(path, day=DAY, slot="08:00", digest="v1"):
    stamp = day + "T08:00:00+08:00"
    item = dict(day=day, slot=slot, digest=digest, source="private source", event_at=stamp,
                acquired_at=stamp, content="private content")
    return store.append(path, item, store.inspect_import(path, item), stamp)


def test_generated_without_attempt_does_not_create_tables(tmp_path):
    path = tmp_path / "test.db"
    with pytest.raises(ValueError):
        store.delivery_status(path, "fixture")
    assert not path.exists()
    save(path)
    before = path.read_bytes()
    assert store.delivery_status(path, "fixture") == []
    assert store.delivery_status(path, "fixture", day=DAY) == [
        dict(day=DAY, slot="08:00", current_version=1, status="not_attempted", latest_attempt=None)]
    assert path.read_bytes() == before


def test_unresolved_across_days_and_correction(tmp_path):
    path = tmp_path / "test.db"
    save(path)
    save(path, slot="14:00")
    save(path, "2026-01-06")
    args = path, DAY, "08:00"
    first = store.reserve_delivery(*args, 1, "fixture")["attempt"]
    store.reserve_delivery(path, DAY, "14:00", 1, "other")
    store.reserve_delivery(path, "2026-01-06", "08:00", 1, "fixture")
    save(path, digest="v2")
    before = path.read_bytes()
    pending = store.delivery_status(path, "fixture")
    assert [(r["day"], r["slot"]) for r in pending] == [(DAY, "08:00"), ("2026-01-06", "08:00")]
    assert pending[0]["current_version"] == 2 and pending[0]["latest_attempt"]["version"] == 1
    assert pending[0]["status"] == "unknown"
    assert path.read_bytes() == before
    assert not store.reserve_delivery(*args, 2, "fixture")["reserved"]
    store.resolve_delivery(path, first, "delivered", "private receipt")
    assert len(store.delivery_status(path, "fixture")) == 1
    morning, noon = store.delivery_status(path, "fixture", day=DAY)
    assert morning["status"] == noon["status"] == "not_attempted"
    assert morning["latest_attempt"]["result"] == "delivered" and noon["latest_attempt"] is None
    retry = store.reserve_delivery(*args, 2, "fixture")
    store.resolve_delivery(path, retry["attempt"], "not_delivered", "private rejection")
    assert store.delivery_status(path, "fixture", day=DAY)[0]["status"] == "not_delivered"
    final = store.reserve_delivery(*args, 2, "fixture")
    store.resolve_delivery(path, final["attempt"], "delivered", "private final")
    report = store.delivery_status(path, "fixture", day=DAY, history=True)[0]
    assert report["status"] == "delivered"
    assert [a["result"] for a in report["attempts"]] == ["delivered", "not_delivered", "delivered"]
    assert "private" not in str(report)


def test_orphaned_pending_record_fails_closed(tmp_path):
    path = tmp_path / "test.db"
    save(path)
    store.reserve_delivery(path, DAY, "08:00", 1, "fixture")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE briefing_attempts SET version=2")
    with pytest.raises(ValueError, match="不一致"):
        store.delivery_status(path, "fixture")


def test_status_in_new_process_does_not_send_or_reserve(tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    path = tmp_path / "briefing.db"
    script = Path(__file__).resolve().parents[1] / "scripts" / "briefing_status.py"

    def run(*args, expected=0):
        before = path.read_bytes() if path.exists() else None
        proc = subprocess.run([sys.executable, str(script), path.name, "--destination", "fixture", *args],
                              cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=15)
        assert proc.returncode == expected, proc.stderr
        assert (path.read_bytes() if path.exists() else None) == before
        assert "private" not in proc.stdout + proc.stderr
        if expected != 2:
            return json.loads(proc.stdout)

    run(expected=2)
    save(path)
    args = path, DAY, "08:00", 1, "fixture"
    first = store.reserve_delivery(*args)
    report = run("--history", expected=1)
    assert report["unknown"] == 1 and report["rows"][0]["attempts"][0]["attempt"] == first["attempt"]
    assert not store.reserve_delivery(*args)["reserved"]
    store.resolve_delivery(path, first["attempt"], "not_delivered", "private evidence")
    assert run() == dict(day=None, unknown=0, rows=[])
    assert run("--day", DAY)["rows"][0]["status"] == "not_delivered"
    run("--day", "2026-02-30", expected=2)


@pytest.mark.parametrize("damage", [
    "evidence=NULL",
    "evidence='   '",
    "resolved_at=NULL",
    "resolved_at='2026-02-30 00:00:00'",
    "started_at='9999-12-31 23:59:59'",
    "result=NULL,evidence=NULL,resolved_at=NULL",
    "result='delivered'",
    "evidence='second'",
])
def test_invalid_history_blocks_reads_retries_and_resolution(tmp_path, damage):
    path = tmp_path / "test.db"
    save(path)
    args = path, DAY, "08:00", 1, "fixture"
    for evidence in ("first", "second"):
        attempt = store.reserve_delivery(*args)["attempt"]
        store.resolve_delivery(path, attempt, "not_delivered", evidence)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"UPDATE briefing_attempts SET {damage} WHERE id=1")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="不一致"):
        store.delivery_status(path, "fixture")
    with pytest.raises(ValueError, match="不一致"):
        store.reserve_delivery(*args)
    with pytest.raises(ValueError, match="不一致"):
        store.resolve_delivery(path, attempt, "not_delivered", "second")
    assert before == path.read_bytes()
    assert store.reserve_delivery(*args[:-1], "unrelated")["reserved"]


def test_receipt_reuse_across_days_and_clock_rollback(tmp_path):
    path = tmp_path / "test.db"
    for day in (DAY, "2026-01-06"):
        save(path, day)
        attempt = store.reserve_delivery(path, day, "08:00", 1, "fixture")["attempt"]
        store.resolve_delivery(path, attempt, "not_delivered", day)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE briefing_attempts SET evidence=? WHERE id=2", (DAY,))
    with pytest.raises(ValueError, match="不一致"):
        store.delivery_status(path, "fixture", day=DAY)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE briefing_attempts SET evidence='unique',resolved_at='9999-12-31 23:59:59' WHERE id=2")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="顺序"):
        store.reserve_delivery(path, "2026-01-06", "08:00", 1, "fixture")
    assert path.read_bytes() == before


def test_manual_receipt_is_bound_to_original_attempt(tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    path = tmp_path / "briefing.db"
    save(path)
    args = path, DAY, "08:00"
    store.reserve_delivery(*args, 1, "fixture")
    save(path, digest="v2")
    script = Path(__file__).resolve().parents[1] / "scripts" / "briefing_receipt.py"

    def run(evidence="private-id\n", code=2, **changes):
        options = dict(destination="fixture", day=DAY, slot="08:00", version="1", attempt="1", result="delivered")
        options.update(changes)
        cmd = [sys.executable, str(script), path.name]
        for key, value in options.items():
            cmd.extend(["--" + key, value])
        before = path.read_bytes()
        proc = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True,
                              encoding="utf-8", input=evidence, timeout=15)
        assert proc.returncode == code, proc.stderr
        assert "private" not in proc.stdout + proc.stderr
        if code:
            assert path.read_bytes() == before
        else:
            return json.loads(proc.stdout)

    run(destination="other")
    run(day="2026-01-06")
    run(slot="14:00")
    run(version="2")
    run(attempt="2")
    run(evidence="private-one\nprivate-two\n")
    run(evidence="")
    assert store.delivery_status(path, "fixture")[0]["status"] == "unknown"
    assert run(code=0)["changed"]
    assert not run(code=0)["changed"]
    run(result="not_delivered")
    run(evidence="private-other")
    status = store.delivery_status(path, "fixture", day=DAY)[0]
    assert status["status"] == "not_attempted" and status["latest_attempt"]["result"] == "delivered"
    assert store.reserve_delivery(*args, 2, "fixture")["reserved"]
    assert run(version="2", attempt="2", result="not_delivered", evidence="private-no", code=0)["changed"]
    assert store.delivery_status(path, "fixture", day=DAY)[0]["status"] == "not_delivered"


@pytest.mark.parametrize("conflict", [False, True])
def test_simultaneous_manual_receipts_keep_one_result(tmp_path, conflict):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "test.db"
    save(path)
    attempt = store.reserve_delivery(path, DAY, "08:00", 1, "fixture")["attempt"]
    target = store.DeliveryTarget("fixture", DAY, "08:00", 1)
    gate = Barrier(2)

    def confirm(result):
        gate.wait(timeout=5)
        try:
            return store.resolve_delivery(path, attempt, result, "receipt", expected=target)
        except ValueError as exc:
            assert "冲突" in str(exc)
            return "conflict"

    results = ["delivered", "not_delivered" if conflict else "delivered"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(confirm, results))
    assert outcomes.count(True) == 1
    assert ("conflict" if conflict else False) in outcomes
    report = store.delivery_status(path, "fixture", day=DAY, history=True)[0]
    assert len(report["attempts"]) == 1 and report["status"] == results[outcomes.index(True)]


def test_restore_comparison_detects_receipt_and_edition_drift(tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    current = tmp_path / "current.db"
    restored = tmp_path / "restored.db"
    script = Path(__file__).resolve().parents[1] / "scripts" / "briefing_status.py"
    save(current)
    restored.write_bytes(current.read_bytes())

    def compare(code, destination="fixture"):
        before = current.read_bytes(), restored.read_bytes()
        cmd = [sys.executable, str(script), current.name, "--compare-restored", restored.name,
               "--destination", destination]
        proc = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=15)
        assert proc.returncode == code, proc.stderr
        assert before == (current.read_bytes(), restored.read_bytes())
        assert not any(value in proc.stdout + proc.stderr for value in ("private", "fixture", "v1"))
        return json.loads(proc.stdout)

    assert compare(1) == dict(checked=0, issues=[])
    attempt = store.reserve_delivery(current, DAY, "08:00", 1, "fixture")["attempt"]
    issue = dict(day=DAY, slot="08:00", missing=1, extra=0, changed=0, edition_changed=False, unknown=True)
    assert compare(1) == dict(checked=1, issues=[issue])
    restored.write_bytes(current.read_bytes())
    issue.update(missing=0)
    assert compare(1)["issues"] == [issue]
    store.resolve_delivery(current, attempt, "delivered", "private receipt")
    issue.update(changed=1)
    assert compare(1)["issues"] == [issue]
    store.resolve_delivery(restored, attempt, "delivered", "private different")
    issue.update(unknown=False)
    assert compare(1)["issues"] == [issue]
    restored.write_bytes(current.read_bytes())
    store.reserve_delivery(restored, DAY, "08:00", 1, "other")
    assert compare(0) == dict(checked=1, issues=[])
    assert compare(1, "other")["issues"][0]["extra"] == 1
    save(current, digest="v2")
    issue.update(changed=0, edition_changed=True)
    assert compare(1)["issues"] == [issue]


def test_restore_comparison_rejects_bad_inputs(tmp_path):
    from scripts.briefing_status import main

    path = tmp_path / "book.db"
    other = tmp_path / "other.db"
    save(path)
    args = [str(path), "--destination", "fixture", "--compare-restored"]
    for flags in ([str(path)], [str(other)], [str(other), "--history"], [str(other), "--day", DAY]):
        with pytest.raises(SystemExit) as exc:
            main(args + flags)
        assert exc.value.code == 2
    assert not other.exists()
    other.write_bytes(path.read_bytes())
    store.reserve_delivery(other, DAY, "08:00", 1, "fixture")
    with closing(sqlite3.connect(other)) as db, db:
        db.execute("DELETE FROM research_briefings")
    with pytest.raises(SystemExit) as exc:
        main(args + [str(other)])
    assert exc.value.code == 2


def test_restored_unknown_slots_do_not_change_each_others_counts(tmp_path):
    current, restored = tmp_path / "current.db", tmp_path / "copy.db"
    save(current)
    save(current, slot="14:00")
    store.reserve_delivery(current, DAY, "08:00", 1, "fixture")
    restored.write_bytes(current.read_bytes())
    store.reserve_delivery(current, DAY, "14:00", 1, "fixture")
    report = store.compare_delivery(current, restored, "fixture")
    assert report["checked"] == 2
    assert [(i["slot"], i["missing"], i["changed"], i["unknown"]) for i in report["issues"]] == [
        ("08:00", 0, 0, True), ("14:00", 1, 0, True)]
