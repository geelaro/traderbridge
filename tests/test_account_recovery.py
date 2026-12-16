"""Offline account recovery with disposable multi-account fixtures only."""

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
])
def test_inconsistent_book_not_exported(book, tmp_path, statement):
    with closing(sqlite3.connect(book)) as db, db:
        db.execute(statement)
    vault = tmp_path / "bad.tbvault"
    with pytest.raises(ValueError):
        backup(book, vault, PASSWORD, accounts=True)
    assert not vault.exists()
