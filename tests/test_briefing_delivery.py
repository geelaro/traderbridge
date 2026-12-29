from contextlib import closing
import sqlite3

import pytest

from analysis.briefing_delta import content_digest
from data import briefings as store


DAY = "2026-01-05"


def save(path, day=DAY, slot="08:00", edition="v1"):
    stamp = day + "T08:00:00+08:00"
    content = "private content " + edition
    item = dict(day=day, slot=slot, digest=content_digest(content), source="private source", event_at=stamp,
                acquired_at=stamp, content=content)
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
    save(path, edition="v2")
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


@pytest.fixture
def status_cli(tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    path = tmp_path / "briefing.db"
    script = Path(__file__).resolve().parents[1] / "scripts" / "briefing_status.py"

    def run(*args, expected=0, destination="fixture"):
        before = path.read_bytes() if path.exists() else None
        proc = subprocess.run([sys.executable, str(script), path.name, "--destination", destination, *args],
                              cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=15)
        assert proc.returncode == expected, proc.stderr
        assert (path.read_bytes() if path.exists() else None) == before
        assert "private" not in proc.stdout + proc.stderr
        if expected != 2:
            return json.loads(proc.stdout)

    return path, run


def test_status_in_new_process_does_not_send_or_reserve(status_cli):
    path, run = status_cli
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
    save(path, edition="v2")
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
    save(current, edition="v2")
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


def test_daily_audit_cli_checks_both_slots_without_writing(status_cli):
    path, query = status_cli

    def run(code, *extra):
        return query("--audit-day", DAY, *extra, destination="private target", expected=code)

    save(path, day="2026-01-06")
    assert run(1)["issues"] == [dict(slot=s, reason="missing") for s in ("08:00", "14:00")]
    run(2, "--history")
    run(2, "--day", DAY)
    run(2, "--compare-restored", path.name)
    save(path)
    save(path, slot="14:00")
    morning = path, DAY, "08:00", 1, "private target"
    first = store.reserve_delivery(*morning)
    assert run(1)["issues"][0]["reason"] == "unknown"
    store.resolve_delivery(path, first["attempt"], "not_delivered", "private rejection")
    assert run(1)["issues"][0]["reason"] == "not_delivered"
    retry = store.reserve_delivery(*morning)
    store.resolve_delivery(path, retry["attempt"], "delivered", "private morning")
    other = store.reserve_delivery(path, DAY, "14:00", 1, "other")
    store.resolve_delivery(path, other["attempt"], "delivered", "private elsewhere")
    assert run(1)["issues"] == [dict(slot="14:00", reason="not_attempted")]
    noon = store.reserve_delivery(path, DAY, "14:00", 1, "private target")
    store.resolve_delivery(path, noon["attempt"], "delivered", "private noon")
    report = run(0)
    assert report["issues"] == [] and report["baseline"] == 1
    assert report["slots"][0] == dict(slot="08:00", current_version=1, status="delivered",
                                      attempts=2, delivered_versions=[1])
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE briefing_attempts SET evidence=NULL WHERE id=?", (noon["attempt"],))
    run(2)


def test_daily_audit_flags_corrections_and_out_of_order_receipts(tmp_path):
    path = tmp_path / "audit.db"

    def deliver(slot, version):
        attempt = store.reserve_delivery(path, DAY, slot, version, "fixture")
        store.resolve_delivery(path, attempt["attempt"], "delivered", f"{slot}-{version}")

    def audit():
        return store.audit_delivery_day(path, "fixture", DAY)

    save(path)
    save(path, slot="14:00")
    deliver("14:00", 1)
    deliver("08:00", 1)
    assert audit()["issues"] == [dict(slot="14:00", reason="order_unconfirmed")]
    save(path, edition="v2")
    assert audit()["issues"] == [dict(slot="08:00", reason="not_attempted"),
                                  dict(slot="14:00", reason="baseline_mismatch")]
    deliver("08:00", 2)
    save(path, slot="14:00", edition="v2")
    deliver("14:00", 2)
    report = audit()
    assert report["baseline"] == 2
    assert report["slots"][0]["delivered_versions"] == [1, 2]
    assert report["issues"] == [dict(slot=s, reason="multiple_deliveries") for s in ("08:00", "14:00")]


def test_daily_audit_does_not_reconstruct_missing_baseline(tmp_path):
    path = tmp_path / "audit.db"
    save(path, slot="14:00")
    save(path)
    report = store.audit_delivery_day(path, "fixture", DAY)
    assert report["baseline"] is None
    assert dict(slot="14:00", reason="baseline_mismatch") in report["issues"]

def test_daily_audit_flags_overlapping_attempts(tmp_path):
    path = tmp_path / "audit.db"
    for slot in ("08:00", "14:00"):
        save(path, slot=slot)
        attempt = store.reserve_delivery(path, DAY, slot, 1, "fixture")
        store.resolve_delivery(path, attempt["attempt"], "delivered", slot)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE briefing_attempts SET resolved_at='2099-01-05 10:00:00' WHERE slot='08:00'")
    report = store.audit_delivery_day(path, "fixture", DAY)
    assert report["issues"] == [dict(slot="14:00", reason="order_unconfirmed")]


def test_range_audit_counts_missing_days_and_isolates_targets(status_cli):
    path, query = status_cli
    last = "2026-01-07"
    for slot in ("08:00", "14:00"):
        save(path, slot=slot)
        save(path, day=last, slot=slot)
        first = store.reserve_delivery(path, DAY, slot, 1, "fixture")
        store.resolve_delivery(path, first["attempt"], "delivered", "private " + slot)
        store.reserve_delivery(path, DAY, slot, 1, "other")
    store.reserve_delivery(path, last, "08:00", 1, "fixture")
    save(path, day=last, edition="correction")
    assert query("--audit-range", DAY, DAY) == dict(
        start=DAY, end=DAY, checked_days=1, passed_days=1, flagged_days=[])
    result = query("--audit-range", DAY, last, expected=1)
    assert result["checked_days"] == 3 and result["passed_days"] == 1
    assert result["flagged_days"] == [
        store.audit_delivery_day(path, "fixture", day) for day in ("2026-01-06", last)]
    absent, corrected = result["flagged_days"]
    assert [s["status"] for s in absent["slots"]] == ["missing", "missing"]
    assert [i["reason"] for i in corrected["issues"]] == ["unknown", "not_attempted", "baseline_mismatch"]


def test_range_audit_boundaries_and_errors(status_cli):
    path, query = status_cli
    save(path)
    for extra in (["--day", DAY], ["--history"], ["--compare-restored", "other.db"], ["--audit-day", DAY]):
        query("--audit-range", DAY, DAY, *extra, expected=2)
    query("--audit-range", "2026-01-06", DAY, expected=2)
    query("--audit-range", "2024-01-01", "2025-01-01", expected=2)
    leap = query("--audit-range", "2024-01-01", "2024-12-31", expected=1)
    assert leap["checked_days"] == len(leap["flagged_days"]) == 366
    assert leap["flagged_days"][59]["day"] == "2024-02-29"


def test_range_checks_reused_receipt_outside_window(status_cli):
    path, query = status_cli
    for day in (DAY, "2026-01-10"):
        save(path, day=day)
        attempt = store.reserve_delivery(path, day, "08:00", 1, "fixture")
        store.resolve_delivery(path, attempt["attempt"], "delivered", "private " + day)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE briefing_attempts SET evidence='private duplicated'")
    query("--audit-range", DAY, DAY, expected=2)


@pytest.mark.parametrize("damage", [
    "UPDATE research_briefings SET content='private damaged' WHERE slot='14:00' AND version=1",
    "UPDATE research_briefings SET content='private damaged' WHERE slot='14:00' AND version=2",
    "UPDATE research_briefings SET content='private damaged' WHERE slot='08:00' AND version=1",
    "DELETE FROM research_briefings WHERE slot='08:00' AND version=1",
    "UPDATE research_briefings SET baseline=1 WHERE slot='08:00'",
])
def test_restore_validates_originals_corrections_and_frozen_baselines(status_cli, damage):
    path, query = status_cli
    save(path)
    save(path, slot="14:00")
    attempt = store.reserve_delivery(path, DAY, "14:00", 1, "fixture")
    store.resolve_delivery(path, attempt["attempt"], "delivered", "private proof")
    save(path, edition="v2")
    save(path, slot="14:00", edition="v2")
    copy = path.with_name("restored.db")
    copy.write_bytes(path.read_bytes())
    assert query("--compare-restored", copy.name) == dict(checked=1, issues=[])
    with closing(sqlite3.connect(copy)) as db, db:
        db.execute(damage)
    before = copy.read_bytes()
    query("--compare-restored", copy.name, expected=2)
    assert copy.read_bytes() == before


def test_restore_detects_relinked_or_replaced_morning_without_its_own_receipt(status_cli):
    path, query = status_cli
    save(path)
    save(path, edition="v2")
    save(path, slot="14:00")
    attempt = store.reserve_delivery(path, DAY, "14:00", 1, "fixture")
    store.resolve_delivery(path, attempt["attempt"], "delivered", "private proof")
    copy = path.with_name("restored.db")
    copy.write_bytes(path.read_bytes())
    with closing(sqlite3.connect(copy)) as db, db:
        db.execute("UPDATE research_briefings SET baseline=1 WHERE slot='14:00'")
    issue = query("--compare-restored", copy.name, expected=1)["issues"][0]
    assert issue["slot"] == "14:00" and issue["edition_changed"] and issue["changed"] == 1
    with closing(sqlite3.connect(copy)) as db, db:
        db.execute("UPDATE research_briefings SET baseline=2 WHERE slot='14:00'")
        db.execute("UPDATE research_briefings SET content=?,digest=? WHERE slot='08:00' AND version=2",
                   ("private replacement", content_digest("private replacement")))
    assert query("--compare-restored", copy.name, expected=1)["issues"] == [issue]


def test_restore_checks_attempted_version_even_after_correction_and_skips_unrelated_day(status_cli):
    path, query = status_cli
    save(path)
    attempt = store.reserve_delivery(path, DAY, "08:00", 1, "fixture")
    store.resolve_delivery(path, attempt["attempt"], "delivered", "private proof")
    save(path, edition="v2")
    save(path, day="2026-01-06")
    store.reserve_delivery(path, "2026-01-06", "08:00", 1, "other")
    copy = path.with_name("restored.db")
    copy.write_bytes(path.read_bytes())
    with closing(sqlite3.connect(copy)) as db, db:
        db.execute("UPDATE research_briefings SET content='private broken' WHERE day='2026-01-06'")
    assert query("--compare-restored", copy.name) == dict(checked=1, issues=[])
    with closing(sqlite3.connect(copy)) as db, db:
        db.execute("UPDATE research_briefings SET content=?,digest=? WHERE day=? AND version=1",
                   ("private older edition", content_digest("private older edition"), DAY))
    issue = query("--compare-restored", copy.name, expected=1)["issues"][0]
    assert issue["changed"] == 1 and not issue["edition_changed"]


def test_prepare_pair_is_atomic_and_target_bound(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "reports.db"
    save(path)
    save(path, slot="14:00")

    def prepare(slot, destination="fixture"):
        return store.prepare_delivery(path, DAY, slot, 1, destination, reserve=True)

    before = path.read_bytes()
    assert store.prepare_delivery(path, DAY, "08:00", 1, "fixture")["ready"]
    assert before == path.read_bytes()
    assert prepare("14:00")["reason"] == "morning_unconfirmed"
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(prepare, ["08:00"] * 4))
    assert sum(r["reserved"] for r in results) == 1
    assert prepare("08:00")["reason"] == "unknown"
    assert prepare("14:00")["reason"] == "morning_unconfirmed"
    first = next(r for r in results if r["reserved"])
    store.resolve_delivery(path, first["attempt"], "not_delivered", "negative")
    retry = prepare("08:00")
    store.resolve_delivery(path, retry["attempt"], "delivered", "morning")
    assert prepare("14:00", "other")["reason"] == "morning_unconfirmed"
    noon = prepare("14:00")
    assert noon["reserved"]
    store.resolve_delivery(path, noon["attempt"], "delivered", "noon")
    assert store.audit_delivery_day(path, "fixture", DAY)["issues"] == []
    save(path, slot="14:00", edition="v2")
    assert store.prepare_delivery(path, DAY, "14:00", 2, "fixture", reserve=True)["reason"] == "already_delivered"


def test_prepare_correction_and_corrupt_baseline(tmp_path):
    path = tmp_path / "reports.db"
    save(path)
    save(path, slot="14:00")
    save(path, edition="v2")
    with pytest.raises(ValueError):
        store.prepare_delivery(path, DAY, "08:00", 1, "fixture", reserve=True)
    assert store.prepare_delivery(path, DAY, "14:00", 1, "fixture")["reason"] == "baseline_mismatch"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE research_briefings SET content='changed' WHERE slot='08:00' AND version=1")
    with pytest.raises(ValueError, match="摘要"):
        store.prepare_delivery(path, DAY, "14:00", 1, "fixture", reserve=True)
    assert store.delivery_status(path, "fixture") == []


def test_prepare_cli_defaults_to_preview(tmp_path, capsys):
    import json
    from scripts.briefing_prepare import main

    path = tmp_path / "reports.db"
    save(path)
    args = [str(path), "--destination", "private-target", "--day", DAY, "--slot", "08:00", "--version", "1"]
    before = path.read_bytes()
    for flags, code, reserved in [([], 0, False), (["--reserve"], 0, True), (["--reserve"], 1, False)]:
        assert main(args + flags) == code
        out = capsys.readouterr().out
        assert "private" not in out
        assert json.loads(out)["reserved"] is reserved
        if not flags:
            assert path.read_bytes() == before


@pytest.mark.parametrize("outcome", ["ok", "timeout", "wrong_chat", "missing_id"])
def test_synthetic_app_pair_has_no_retry_or_real_content(tmp_path, monkeypatch, capsys, outcome):
    import json
    from types import SimpleNamespace
    from scripts import briefing_smoke as smoke

    path = tmp_path / "pair.smoke.db"
    chat = "oc_fixture"
    args = ["--send", "--db", str(path), "--chat-id", chat]
    sent = []

    def post(url, **kwargs):
        assert not kwargs["allow_redirects"]
        if "/auth/" in url:
            return SimpleNamespace(status_code=200, json=lambda: dict(code=0, tenant_access_token="test-token"))
        body = kwargs["json"]
        sent.append(body)
        assert body["receive_id"] == chat
        if outcome == "timeout":
            raise smoke.requests.Timeout("private")
        data = dict(chat_id="wrong" if outcome == "wrong_chat" else chat,
                    message_id=None if outcome == "missing_id" else f"test-message-{len(sent)}")
        return SimpleNamespace(status_code=200, json=lambda: dict(code=0, data=data))

    monkeypatch.setattr(smoke.requests, "post", post)
    monkeypatch.setenv("FEISHU_CHAT_ID", chat)
    monkeypatch.setenv("FEISHU_APP_ID", "test-app")
    monkeypatch.setenv("FEISHU_APP_SECRET", "private")
    assert smoke.main([]) == 0
    with pytest.raises(SystemExit):
        smoke.main(args[:-1] + ["oc_wrong"])
    assert not sent and not path.exists()
    for _ in range(2):
        if outcome == "ok":
            assert smoke.main(["--send", "--db", str(path), "--channel", "app"]) == 0
            assert smoke.main(["--status", "--db", str(path), "--channel", "app"]) == 0
        else:
            with pytest.raises(SystemExit):
                smoke.main(args)
    assert len(sent) == (2 if outcome == "ok" else 1)
    assert len({body["uuid"] for body in sent}) == len(sent)
    assert [json.loads(body["content"])["text"] for body in sent] == [
        content for _, content in smoke.MESSAGES[:len(sent)]
    ]
    captured = capsys.readouterr()
    for secret in ("private", "test-token", chat):
        assert secret not in captured.err + captured.out


@pytest.fixture
def local_feishu(tmp_path, monkeypatch):
    from scripts import briefing_smoke as smoke
    monkeypatch.setattr(smoke, "ROOT", tmp_path)
    for name in ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_CHAT_ID", "FEISHU_WEBHOOK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(smoke.requests, "post", lambda *a, **kw: pytest.fail("Unexpected request"))
    return smoke


def test_local_config_is_offline_and_redacted(local_feishu, tmp_path, monkeypatch, capsys):
    smoke = local_feishu
    env = tmp_path / ".env"
    env.write_text("FEISHU_APP_ID=cli_sample\nFEISHU_APP_SECRET=private\nFEISHU_CHAT_ID=oc_file\n",
                   encoding="utf-8-sig")
    monkeypatch.setenv("FEISHU_CHAT_ID", "oc_shell")
    assert smoke.main(["--check"]) == 0
    assert smoke.target_alias("oc_shell") in capsys.readouterr().out
    assert smoke.main(["--status"]) == 1
    monkeypatch.setenv("FEISHU_WEBHOOK", "https://open.feishu.cn/open-apis/bot/v2/hook/private")
    with pytest.raises(SystemExit):
        smoke.main(["--send"])
    assert smoke.main(["--check", "--channel", "app"]) == 0
    assert not (tmp_path / "feishu.smoke.db").exists()
    captured = capsys.readouterr()
    assert all(secret not in captured.out + captured.err for secret in ("private", "oc_shell", "oc_file"))


@pytest.mark.parametrize("fails", [False, True])
def test_local_webhook_pair_keeps_unknown_receipts(local_feishu, tmp_path, monkeypatch, capsys, fails):
    from types import SimpleNamespace
    smoke = local_feishu
    hook = "https://open.feishu.cn/open-apis/bot/v2/hook/private-hook"
    (tmp_path / ".env").write_text(f"FEISHU_WEBHOOK={hook}\n")
    calls = []

    def post(url, **kwargs):
        assert url == hook and not kwargs["allow_redirects"]
        calls.append(kwargs["json"]["content"]["text"])
        if fails:
            raise smoke.requests.Timeout(hook)
        return SimpleNamespace(status_code=200, json=lambda: {"code": 0})

    monkeypatch.setattr(smoke.requests, "post", post)
    if fails:
        with pytest.raises(SystemExit):
            smoke.main(["--send"])
    else:
        assert smoke.main(["--send"]) == 0
    with pytest.raises(SystemExit):
        smoke.main(["--send"])
    assert smoke.main(["--status"]) == 1
    assert calls == [s for _, s in smoke.MESSAGES[:1 if fails else 2]]
    captured = capsys.readouterr()
    assert "unknown" in captured.out and "private-hook" not in captured.out + captured.err


@pytest.mark.parametrize("channel", ["app", "webhook"])
def test_manual_release_of_reviewed_edition(local_feishu, tmp_path, monkeypatch, capsys, channel):
    import json
    from types import SimpleNamespace
    from scripts import briefing_send as send

    monkeypatch.setattr(send, "ROOT", tmp_path)
    monkeypatch.setenv("FEISHU_CHAT_ID", "oc_sample")
    monkeypatch.setenv("FEISHU_APP_ID", "app")
    monkeypatch.setenv("FEISHU_APP_SECRET", "private-secret")
    monkeypatch.setenv("FEISHU_WEBHOOK", "https://open.feishu.cn/open-apis/bot/v2/hook/private")
    db = tmp_path / "archive.db"
    save(db)
    save(db, slot="14:00")
    base = [str(db), "--channel", channel, "--day", DAY, "--version", "1", "--slot"]
    before = db.read_bytes()
    assert send.main(base + ["14:00"]) == 1
    capsys.readouterr()
    assert send.main(base + ["08:00"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert db.read_bytes() == before
    with pytest.raises(SystemExit):
        send.main(base + ["08:00", "--send", "--confirm", "wrong"])
    assert db.read_bytes() == before
    capsys.readouterr()
    posts = []

    def post(url, **kwargs):
        if "/auth/" in url:
            return SimpleNamespace(status_code=200, json=lambda: dict(code=0, tenant_access_token="secret"))
        posts.append(kwargs["json"])
        return SimpleNamespace(status_code=200, json=lambda: dict(
            code=0, data=dict(chat_id="oc_sample", message_id=f"id-{len(posts)}")))

    monkeypatch.setattr(send.requests, "post", post)
    for slot in ("08:00", "14:00"):
        assert send.main(base + [slot]) == 0
        token = json.loads(capsys.readouterr().out)["confirm"]
        cmd = base + [slot, "--send", "--confirm", token]
        assert send.main(cmd) == (1 if channel == "webhook" else 0)
        result = json.loads(capsys.readouterr().out)
        assert send.main(cmd) == 1
        if channel == "webhook":
            assert result["status"] == "unknown"
            if slot == "08:00":
                assert send.main(base + ["14:00"]) == 1
            store.resolve_delivery(db, result["attempt"], "delivered", "receipt-" + slot)
        captured = capsys.readouterr()
        assert "private" not in captured.out + captured.err
    assert len(posts) == 2
    assert store.audit_delivery_day(db, plan["destination"], DAY)["issues"] == []


@pytest.mark.parametrize("change", ["retry", "app", "concurrent"])
def test_release_rechecks_preview_before_reserving(local_feishu, tmp_path, monkeypatch, capsys, change):
    import json
    from scripts import briefing_send as send

    monkeypatch.setattr(send, "ROOT", tmp_path)
    monkeypatch.setenv("FEISHU_CHAT_ID", "oc_sample")
    monkeypatch.setenv("FEISHU_APP_ID", "app")
    monkeypatch.setenv("FEISHU_APP_SECRET", "private-secret")
    db = tmp_path / "archive.db"
    save(db)
    args = [str(db), "--day", DAY, "--version", "1", "--slot", "08:00"]
    assert send.main(args) == 0
    plan = json.loads(capsys.readouterr().out)
    cmd = args + ["--send", "--confirm", plan["confirm"]]

    def competing_attempt():
        attempt = store.reserve_delivery(db, DAY, "08:00", 1, plan["destination"])["attempt"]
        store.resolve_delivery(db, attempt, "not_delivered", "negative")
        return "token"

    if change == "concurrent":
        monkeypatch.setattr(send, "app_token", lambda *_: competing_attempt())
        assert send.main(cmd) == 1
        assert json.loads(capsys.readouterr().out)["reason"] == "preview_changed"
    else:
        if change == "retry":
            competing_attempt()
        else:
            monkeypatch.setenv("FEISHU_APP_ID", "other")
        with pytest.raises(SystemExit):
            send.main(cmd)
    assert send.main(args) == 0
    assert json.loads(capsys.readouterr().out)["confirm"] != plan["confirm"]
    rows = store.delivery_status(db, plan["destination"], day=DAY, history=True)
    assert len(rows[0]["attempts"]) == (0 if change == "app" else 1)


@pytest.mark.parametrize("channel,code,message_id", [
    ("app", False, "id"), ("webhook", False, None), ("webhook", 0.0, None),
    ("app", 0, True), ("app", 0, " "), ("app", 0, "id\n"), ("app", 0, ["id"]),
])
def test_malformed_feishu_receipt_stays_unknown(local_feishu, tmp_path, monkeypatch, capsys,
                                                 channel, code, message_id):
    import json
    from types import SimpleNamespace
    from scripts import briefing_send as send

    monkeypatch.setattr(send, "ROOT", tmp_path)
    monkeypatch.setenv("FEISHU_CHAT_ID", "oc_sample")
    monkeypatch.setenv("FEISHU_APP_ID", "app")
    monkeypatch.setenv("FEISHU_APP_SECRET", "private-secret")
    monkeypatch.setenv("FEISHU_WEBHOOK", "https://open.feishu.cn/open-apis/bot/v2/hook/private")
    db = tmp_path / "archive.db"
    save(db)
    args = [str(db), "--channel", channel, "--day", DAY, "--version", "1", "--slot", "08:00"]
    assert send.main(args) == 0
    cmd = args + ["--send", "--confirm", json.loads(capsys.readouterr().out)["confirm"]]
    posts = []

    def post(url, **kwargs):
        if "/auth/" in url:
            return SimpleNamespace(status_code=200, json=lambda: dict(code=0, tenant_access_token="private"))
        posts.append(url)
        return SimpleNamespace(status_code=200, json=lambda: dict(
            code=code, data=dict(chat_id="oc_sample", message_id=message_id)))

    monkeypatch.setattr(send.requests, "post", post)
    with pytest.raises(SystemExit):
        send.main(cmd)
    assert send.main(cmd) == 1
    captured = capsys.readouterr()
    assert "private" not in captured.err + captured.out
    blocked = json.loads(captured.out)
    assert blocked["reason"] == "unknown"
    assert blocked["context"]["previous"]["attempt"] == 1
    assert len(posts) == 1


@pytest.mark.parametrize("channel", ["app", "webhook"])
def test_local_channel_receipt_is_bound_to_configured_target(local_feishu, tmp_path, monkeypatch, capsys, channel):
    import io
    import json
    from scripts import briefing_receipt, briefing_status, briefing_target

    monkeypatch.setattr(briefing_target, "ROOT", tmp_path)
    key, target = (("FEISHU_CHAT_ID", "oc_private") if channel == "app" else
                   ("FEISHU_WEBHOOK", "https://open.feishu.cn/open-apis/bot/v2/hook/private"))
    monkeypatch.setenv(key, target)
    db = tmp_path / "archive.db"
    save(db)
    alias = briefing_target.archive_alias(target)
    attempt = store.reserve_delivery(db, DAY, "08:00", 1, alias)["attempt"]
    args = [str(db), "--channel", channel, "--day", DAY]
    assert briefing_status.main(args) == 1
    assert json.loads(capsys.readouterr().out)["unknown"] == 1
    with pytest.raises(SystemExit):
        briefing_status.main(args + ["--destination", alias])
    cmd = args + ["--slot", "08:00", "--version", "1", "--attempt", str(attempt), "--result", "delivered"]
    monkeypatch.setenv(key, target + "2")
    monkeypatch.setattr(briefing_receipt.sys, "stdin", io.StringIO("private-id\n"))
    with pytest.raises(SystemExit):
        briefing_receipt.main(cmd)
    monkeypatch.setenv(key, target)
    assert briefing_status.main(args) == 1
    monkeypatch.setattr(briefing_receipt.sys, "stdin", io.StringIO("private-id\n"))
    assert briefing_receipt.main(cmd) == 0
    assert briefing_status.main(args) == 0
    captured = capsys.readouterr()
    assert "private" not in captured.err + captured.out
    assert store.delivery_status(db, alias, day=DAY)[0]["status"] == "delivered"


def test_due_slots_use_singapore_time_and_validate_receipts(tmp_path):
    from datetime import datetime

    path = tmp_path / "research.db"

    def due(instant):
        return store.audit_due(path, "fixture", datetime.fromisoformat(instant))

    assert not due("2026-01-04T23:59+00:00")["slots"] and not path.exists()
    save(path)
    save(path, slot="14:00")
    key = store.reserve_delivery(path, DAY, "08:00", 1, "fixture")["attempt"]
    before = path.read_bytes()
    assert due("2026-01-05T00:00+00:00")["issues"] == [dict(slot="08:00", reason="unknown")]
    assert path.read_bytes() == before
    store.resolve_delivery(path, key, "delivered", "receipt")
    assert not due("2026-01-05T13:59+08:00")["issues"]
    assert due("2026-01-05T06:00+00:00")["issues"] == [dict(slot="14:00", reason="not_attempted")]
    save(path, edition="v2")
    assert dict(slot="14:00", reason="baseline_mismatch") in due("2026-01-05T14:00+08:00")["issues"]
    assert not due("2026-01-05T16:00+00:00")["slots"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE research_briefings SET content='changed' WHERE slot='14:00'")
    with pytest.raises(ValueError):
        due("2026-01-05T14:00+08:00")


def test_scheduler_logs_only_changed_due_states(tmp_path, monkeypatch):
    from datetime import datetime
    from api import archive_scheduler as job

    path = tmp_path / "research.db"
    monkeypatch.setenv("TRADERBRIDGE_DB", str(path))
    logs = []
    monkeypatch.setattr(job.logger, "warning", lambda *args: logs.append(args))
    now = datetime.fromisoformat(DAY + "T14:00+08:00")
    previous = None
    for _ in range(2):
        previous = job.check_briefings(now, "fixture", previous)
    assert len(logs) == 1 and not path.exists()
    save(path)
    for _ in range(2):
        previous = job.check_briefings(now, "fixture", previous)
    assert len(logs) == 2 and "private" not in str(logs)
    assert previous["issues"][-1]["reason"] == "missing"
