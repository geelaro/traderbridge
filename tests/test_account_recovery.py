"""Offline account recovery with disposable multi-account fixtures only."""

import json
import sqlite3
import sys
from contextlib import closing

import pytest

from api.services.accounts import overview
from data import account_ledger as ledger
from data.ledger_backup import backup, restore
from scripts import ledger_backup as cli

PASSWORD = "临时验收-only-for-tests"


def entry(ref, kind="opening", qty="10", price="50", line=2):
    return dict(external_id=ref, symbol="GOOGL", day="2025-02-03", kind=kind,
                quantity=qty, price=price, fee="1" if kind == "sell" else "0", line=line)


@pytest.fixture
def book(tmp_path):
    path = tmp_path / "sample.pios.db"
    with ledger.transaction(path, create=True) as db:
        a = ledger.register(db, "IBKR", "样本甲")
        b = ledger.register(db, "LONGPORT", "样本乙")
        ledger.register(db, "OTHER", "空户")
        ledger.insert(db, a, [entry("same-ref")])
        ledger.insert(db, b, [entry("same-ref", price="75")])
        old = ledger.insert(db, a, [entry("sale", "sell", "1", "55")])
        ledger.undo(db, a, old)
        ledger.insert(db, a, [entry("sale", "sell", "2", "60"), entry("add", "buy", "1", "50", 3)])
    return path


def test_cli_round_trip_and_undo(book, tmp_path, monkeypatch, capsys):
    vault = tmp_path / "sample.tbvault"
    restored = tmp_path / "new.pios.db"
    before = overview(book, "GOOGL")
    answers = iter([PASSWORD] * 3)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(answers))
    for action, source, target in [("backup", book, vault), ("restore", vault, restored)]:
        monkeypatch.setattr(sys, "argv", ["ledger_backup", action, "--accounts", str(source), str(target)])
        cli.main()
    assert PASSWORD not in capsys.readouterr().out
    assert all(value.encode() not in vault.read_bytes() for value in ("样本甲", "GOOGL", "same-ref"))
    assert overview(restored, "GOOGL") == before
    left, right, empty = before["accounts"]
    assert [a["balances"][0]["basis"] for a in (left, right)] == ["450", "750"]
    assert left["balances"][0]["realized"] == "19"
    assert left["entries"][1]["undone_at"] and empty["status"] == "empty"
    with ledger.transaction(restored, write=True) as db:
        with pytest.raises(sqlite3.IntegrityError):
            ledger.insert(db, left["account"], [entry("same-ref")])
        ledger.undo(db, left["account"], left["last_batch"])
    changed = overview(restored, "GOOGL")
    assert changed["accounts"][1:] == [right, empty]
    assert changed["balances"] == [dict(symbol="GOOGL", quantity="20", basis="1250", realized="0")]
    assert overview(book, "GOOGL") == before


def test_wrong_format_password_tampering_and_collision(book, tmp_path):
    vault = tmp_path / "sample.tbvault"
    restored = tmp_path / "new.pios.db"
    backup(book, vault, PASSWORD, accounts=True)
    blob = vault.read_bytes()
    with pytest.raises(ValueError):
        restore(vault, tmp_path / "manual.db", PASSWORD)
    with pytest.raises(ValueError):
        restore(vault, restored, "incorrect-password", accounts=True)
    with pytest.raises(FileExistsError):
        restore(vault, book, PASSWORD, accounts=True)
    vault.write_bytes(blob[:-1] + bytes([blob[-1] ^ 1]))
    with pytest.raises(ValueError):
        restore(vault, restored, PASSWORD, accounts=True)
    assert not restored.exists()
    vault.write_bytes(blob)
    (tmp_path / "new.pios.db-wal").touch()
    with pytest.raises(FileExistsError):
        restore(vault, restored, PASSWORD, accounts=True)
    assert not restored.exists()


@pytest.mark.parametrize("statement", [
    "UPDATE pios_entries SET undone_at='invalid' WHERE external_id='add'",
    "UPDATE pios_entries SET account_id='missing' WHERE id=1",
    "UPDATE pios_entries SET quantity='100' WHERE kind='sell'",
    "UPDATE pios_entries SET price='NaN' WHERE id=1",
    "PRAGMA user_version=2",
    "ALTER TABLE pios_accounts ADD COLUMN private_note TEXT",
    "CREATE TABLE sqliteXcustom (id INTEGER)",
])
def test_inconsistent_book_not_exported(book, tmp_path, statement):
    with closing(sqlite3.connect(book)) as db, db:
        db.execute(statement)
    vault = tmp_path / "bad.tbvault"
    with pytest.raises(ValueError):
        backup(book, vault, PASSWORD, accounts=True)
    assert not vault.exists()


def test_analyzed_book_can_write_and_round_trip(book, tmp_path):
    with closing(sqlite3.connect(book)) as db, db:
        db.execute("ANALYZE")
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_stat1'").fetchone()
    with ledger.transaction(book, write=True) as db:
        ledger.register(db, "OTHER", "新增账户")
    vault = tmp_path / "analyzed.tbvault"
    restored = tmp_path / "restored.pios.db"
    backup(book, vault, PASSWORD, accounts=True)
    restore(vault, restored, PASSWORD, accounts=True)
    assert overview(restored, "GOOGL") == overview(book, "GOOGL")


def test_unrestorable_active_refs_not_exported(book, tmp_path):
    with ledger.transaction(book, write=True) as db:
        db.execute("DROP INDEX pios_active_ref")
        ledger.insert(db, ledger.accounts(db)[0]["id"], [entry("same-ref", "buy")])
    vault = tmp_path / "invalid.tbvault"
    with pytest.raises(ValueError, match="试恢复失败"):
        backup(book, vault, PASSWORD, accounts=True)
    assert not vault.exists()


def test_decision_versions_survive_restore_and_reject_forks(book, tmp_path):
    action = dict(asset_id="research:amazon", horizon="short", previous=0, status="watch")
    snap = dict(action=action, wealth_version=0, budget_version=0)
    with ledger.transaction(book, write=True) as db:
        assert ledger.decisions(db) == []
        ledger.append_decision(db, snap, "2026-02-01")
        with pytest.raises(ValueError, match="决策已修订"):
            ledger.append_decision(db, snap, "2026-02-01")
        action.update(previous=1, status="defer")
        ledger.append_decision(db, snap, "2026-02-02")
        before = ledger.decisions(db)
    vault, restored = tmp_path / "decisions.vault", tmp_path / "new.pios.db"
    backup(book, vault, PASSWORD, accounts=True)
    restore(vault, restored, PASSWORD, accounts=True)
    with ledger.transaction(restored) as db:
        assert ledger.decisions(db, "research:amazon", "short") == before
        assert ledger.decisions(db, "research:amazon", "core") == []
    with ledger.transaction(book, write=True) as db:
        db.execute("UPDATE pios_decisions SET version=3 WHERE version=2")
    with pytest.raises(ValueError, match="决策版本链"):
        backup(book, tmp_path / "bad.vault", PASSWORD, accounts=True)


def test_sim_plan_version_and_check_history(book, tmp_path):
    action = dict(asset_id="research:amazon", horizon="medium", previous=0, status="approved")
    with ledger.transaction(book, write=True) as db:
        key = ledger.append_decision(db, dict(action=action, wealth_version=0, budget_version=0), "t1")
        assert ledger.sim_plans(db) == []
        assert db.execute("PRAGMA user_version").fetchone()[0] == 5
        account = ledger.accounts(db)[0]["id"]
        snapshot = dict(terms=dict(action, decision_id=key, account_id=account))
        plan = ledger.save_sim_plan(db, snapshot, "t2")
        with pytest.raises(ValueError, match="已有模拟计划"):
            ledger.save_sim_plan(db, snapshot, "t3")
        ledger.save_sim_check(db, plan, dict(status="blocked"), "t4")
        before = ledger.sim_plans(db), ledger.sim_checks(db, plan)
    vault, restored = tmp_path / "plans.vault", tmp_path / "new.pios.db"
    backup(book, vault, PASSWORD, accounts=True)
    restore(vault, restored, PASSWORD, accounts=True)
    with ledger.transaction(restored) as db:
        assert (ledger.sim_plans(db), ledger.sim_checks(db, plan)) == before
    with ledger.transaction(book, write=True) as db:
        db.execute("UPDATE pios_sim_checks SET snapshot=?", ('{"status":"executed"}',))
    with pytest.raises(ValueError, match="触发记录"):
        backup(book, tmp_path / "broken.vault", PASSWORD, accounts=True)


def test_sim_receipts_are_account_scoped_and_restored(book, tmp_path):
    with ledger.transaction(book, write=True) as db:
        assert ledger.sim_events(db) == []
        accounts = ledger.accounts(db)
        for a in accounts[:2]:
            event = dict(account_id=a["id"], kind="unmatched", ref="same", symbol="GOOGL")
            snap = dict(event=event, report=None)
            ledger.append_sim_event(db, snap, "t1")
        with pytest.raises(sqlite3.IntegrityError):
            ledger.append_sim_event(db, snap, "t2")
        before = ledger.sim_events(db)
    vault, restored = tmp_path / "sim.vault", tmp_path / "restore.pios.db"
    backup(book, vault, PASSWORD, accounts=True)
    restore(vault, restored, PASSWORD, accounts=True)
    with ledger.transaction(restored) as db:
        assert ledger.sim_events(db) == before
        assert len(ledger.sim_events(db, key=(a["id"], "same"))) == 1
    with ledger.transaction(book, write=True) as db:
        db.execute("UPDATE pios_sim_events SET ref='other' WHERE id=1")
    with pytest.raises(ValueError, match="回执与索引"):
        backup(book, tmp_path / "bad.vault", PASSWORD, accounts=True)


def test_review_history_and_pending_proposal_restore(book, tmp_path):
    key = ("research:alphabet-a", "medium", 1)
    note = dict(asset_id=key[0], horizon=key[1], opportunity_version=1, previous=0,
                proposal="重新检查", outcome="pending")
    case = dict(opportunity=dict(item=dict(asset_id=key[0], horizon=key[1], due="2026-05-01"),
                                 version=1), traded=False, links=[])
    snap = dict(note=note, case=case, proposal_status="pending")
    with ledger.transaction(book, write=True) as db:
        assert ledger.opportunity_reviews(db) == []
        ledger.append_opportunity_review(db, snap, "2026-04-10")
        with pytest.raises(ValueError, match="复盘已有新版本"):
            ledger.append_opportunity_review(db, snap, "2026-04-11")
        note.update(previous=1, outcome="good")
        ledger.append_opportunity_review(db, snap, "2026-05-02")
        before = ledger.opportunity_reviews(db, key)
    vault, restored = tmp_path/"reviews.vault", tmp_path/"reviews.pios.db"
    backup(book, vault, PASSWORD, accounts=True)
    restore(vault, restored, PASSWORD, accounts=True)
    with ledger.transaction(restored) as db:
        assert ledger.opportunity_reviews(db) == before
    with ledger.transaction(restored, write=True) as db:
        db.execute("UPDATE pios_opportunity_reviews SET version=3 WHERE version=2")
    with pytest.raises(ValueError, match="复盘版本"):
        backup(restored, tmp_path/"bad-review.vault", PASSWORD, accounts=True)


def test_compare_accounts_read_only_and_redacted(book, tmp_path, monkeypatch, capsys):
    vault = tmp_path / "before.tbvault"
    old = tmp_path / "old.pios.db"
    backup(book, vault, PASSWORD, accounts=True)
    restore(vault, old, PASSWORD, accounts=True)
    monkeypatch.setattr(sys, "argv", ["ledger_backup", "compare", "--accounts", str(old), str(book)])
    cli.main()
    assert json.loads(capsys.readouterr().out)["changes"] == {}
    with ledger.transaction(book, write=True) as db:
        ledger.register(db, "OTHER", "新增账户")
        db.execute("UPDATE pios_accounts SET alias='已修改' WHERE alias='样本甲'")
        db.execute("DELETE FROM pios_accounts WHERE alias='空户'")
    before = old.read_bytes(), book.read_bytes()
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    output = capsys.readouterr().out
    assert not any(value in output for value in ("样本甲", "已修改", "GOOGL", "新增账户", str(book)))
    assert json.loads(output) == dict(restored_version=1, current_version=1, reordered=False,
                                      changes={"pios_accounts": dict(added=1, missing=1, changed=1)})
    assert before == (old.read_bytes(), book.read_bytes())


def test_compare_rejects_same_missing_and_future_books(book, tmp_path):
    from data.ledger_backup import compare_accounts

    with pytest.raises(ValueError):
        compare_accounts(book, book)
    other = tmp_path / "future.pios.db"
    with pytest.raises(FileNotFoundError):
        compare_accounts(book, other)
    assert not other.exists()
    with ledger.transaction(other, create=True) as db:
        db.execute("PRAGMA user_version=12")
    with pytest.raises(ValueError, match="兼容"):
        compare_accounts(book, other)


def test_compare_registration_order_and_schema_only(book, tmp_path, monkeypatch, capsys):
    other = tmp_path / "new.pios.db"
    other.write_bytes(book.read_bytes())
    monkeypatch.setattr(sys, "argv", ["ledger_backup", "compare", "--accounts", str(book), str(other)])
    with ledger.transaction(other, write=True) as db:
        ledger.enable_funds(db)
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert json.loads(capsys.readouterr().out) == dict(restored_version=1, current_version=2,
                                                     changes={}, reordered=False)
    with ledger.transaction(other, write=True) as db:
        db.execute("UPDATE pios_accounts SET rowid=10 WHERE rowid=1")
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert json.loads(capsys.readouterr().out)["reordered"]


def test_verify_links_no_references_or_invalid_source(book, tmp_path, monkeypatch, capsys):
    source = tmp_path / "research.db"
    monkeypatch.setattr(sys, "argv", ["ledger_backup", "verify-links", "--accounts", str(book), str(source)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2 and not source.exists()
    source.touch()
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert all(not row["checked"] for row in json.loads(capsys.readouterr().out).values())


def _archive(book, day="2025-02-03", value="500"):
    from data import wealth_archive
    with ledger.transaction(book) as db:
        account = ledger.accounts(db)[0]["id"]
    wealth_archive.record(book, dict(
        plan=dict(base="USD", scope={account: "invest"}, day=day, prices={}, rates={}),
        ledger_revision="a" * 64,
        result=dict(lines=[dict(account_id=account, kind="security", name="GOOGL", value=value)])))
    return wealth_archive.location(book)


def test_archive_cli_roundtrip_and_private_comparison(book, tmp_path, monkeypatch, capsys):
    from data import wealth_archive

    archive = _archive(book)
    vault = tmp_path / "archive.tbvault"
    other = tmp_path / "copy.pios.db"
    other.write_bytes(book.read_bytes())
    before = book.read_bytes(), archive.read_bytes()
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: PASSWORD)

    def run(action, source, target):
        monkeypatch.setattr(sys, "argv", ["ledger_backup", action, "--wealth-archive", str(source), str(target)])
        cli.main()

    run("backup", book, vault)
    assert b"GOOGL" not in vault.read_bytes()
    run("restore", vault, other)
    assert wealth_archive.location(other).exists()
    assert before == (book.read_bytes(), archive.read_bytes())
    assert other.read_bytes() == book.read_bytes()
    capsys.readouterr()
    run("compare", other, book)
    assert json.loads(capsys.readouterr().out) == dict(book_changed=False, changes=dict(added=0, missing=0, changed=0))
    _archive(book, "2025-02-04")
    _archive(other, "2025-02-05")
    with closing(sqlite3.connect(archive)) as db, db:
        db.execute("UPDATE valuations SET payload=replace(payload, 'GOOGL', 'MSFT') WHERE day='2025-02-03'")
    with pytest.raises(SystemExit) as error:
        run("compare", other, book)
    assert error.value.code == 1
    assert json.loads(capsys.readouterr().out)["changes"] == dict(added=1, missing=1, changed=1)


def test_archive_rejects_unpaired_ledger_conflicts_and_wrong_vault(book, tmp_path):
    from data import wealth_archive
    from data.ledger_backup import backup_archive, restore_archive

    vault = tmp_path / "snap.tbvault"
    other = tmp_path / "other.pios.db"
    target = wealth_archive.location(other)
    with pytest.raises(sqlite3.OperationalError):
        backup_archive(book, vault, PASSWORD)
    assert not wealth_archive.location(book).exists()
    _archive(book)
    backup_archive(book, vault, PASSWORD)
    with pytest.raises(ValueError):
        restore(vault, other, PASSWORD, accounts=True)
    other.write_bytes(book.read_bytes())
    with ledger.transaction(other, write=True) as db:
        ledger.register(db, "OTHER", "新增")
    with pytest.raises(ValueError, match="同一备份时点"):
        restore_archive(vault, other, PASSWORD)
    other.write_bytes(book.read_bytes())
    with pytest.raises(ValueError):
        restore_archive(vault, other, "incorrect-password")
    assert not target.exists()
    target.with_name(target.name + "-wal").touch()
    with pytest.raises(FileExistsError):
        restore_archive(vault, other, PASSWORD)
    assert not target.exists()
    before = wealth_archive.location(book).read_bytes()
    with pytest.raises(FileExistsError):
        restore_archive(vault, book, PASSWORD)
    assert before == wealth_archive.location(book).read_bytes()


def test_archive_malformed_or_unrelated_records_are_not_exported(book, tmp_path):
    from data.ledger_backup import backup_archive

    archive = _archive(book)
    vault = tmp_path / "snap.tbvault"
    with closing(sqlite3.connect(archive)) as db:
        original = db.execute("SELECT payload FROM valuations").fetchone()[0]
        for invalid in ('{}', original.replace('"500"', '"NaN"'), original.replace("2025-02-03", "2025-02-04"),
                        original.replace('"account_id": "', '"account_id": "unrelated-')):
            with db:
                db.execute("UPDATE valuations SET payload=?", (invalid,))
            with pytest.raises((KeyError, ValueError)):
                backup_archive(book, vault, PASSWORD)
            assert not vault.exists()


def test_stale_archive_blocks_ledger_restore(book, tmp_path):
    from data import wealth_archive

    vault = tmp_path / "book.tbvault"
    backup(book, vault, PASSWORD, accounts=True)
    target = tmp_path / "new.pios.db"
    stale = wealth_archive.location(target)
    stale.write_bytes(b"unrelated")
    with pytest.raises(FileExistsError):
        restore(vault, target, PASSWORD, accounts=True)
    assert stale.read_bytes() == b"unrelated" and not target.exists()
