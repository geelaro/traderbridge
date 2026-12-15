"""R01B rehearsal using only disposable SQLite files and synthetic manual entries."""

import os
import sqlite3
import subprocess
from contextlib import closing
from decimal import Decimal

import pytest

from api.schemas.holdings import Entry, Undo
from data import holdings
from data.cache import CacheManager


def test_isolated_wal_backup_restore_and_rollback(tmp_path):
    original = tmp_path / "sample.db"
    backup = tmp_path / "backup.db"
    restored = tmp_path / "restored.db"
    with closing(CacheManager(original)) as cache:
        cache.init_schema()
        cache.save_risk_state("sentinel", "untouched")
        assert cache.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        with holdings.ledger(original, writing=True) as db:
            for i, (kind, qty, price) in enumerate([("opening", 10, 50), ("sell", 2, 60), ("buy", 1, 55)]):
                holdings.record(db, Entry(symbol="GOOGL", day="2025-02-03", revision=i,
                                          kind=kind, quantity=qty, price=price))
            holdings.record(db, Undo(symbol="GOOGL", kind="undo", revision=3, entry_id=3))
        with holdings.ledger(original) as db:
            rows = holdings.entries(db)
            assert db.execute("SELECT value FROM risk_state WHERE key='sentinel'").fetchone()[0] == "untouched"
        with closing(sqlite3.connect(backup)) as dest:
            cache.conn.backup(dest)

    with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as source:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            source.execute("UPDATE manual_entries SET cancelled=1")
        with closing(sqlite3.connect(restored)) as dest:
            source.backup(dest)

    with holdings.ledger(restored) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        db.execute("BEGIN IMMEDIATE")
        db.execute("ALTER TABLE manual_entries ADD COLUMN test_account TEXT")
        db.execute("UPDATE manual_entries SET cancelled=1")
        db.rollback()
        recovered = holdings.entries(db)
        assert recovered == rows
        balances = holdings.balances(recovered)
        # Replay annotates sells with realized P&L. Preserve the original raw rows.
        assert balances == holdings.balances([row.copy() for row in rows])
        assert holdings.revision(recovered) == 4
        pos = balances["GOOGL"]
        assert (pos["quantity"], pos["basis"], pos["realized"]) == (8, Decimal("400"), Decimal("20"))
        holdings.record(db, Entry(symbol="GOOGL", day="2025-02-04", revision=4,
                                  kind="sell", quantity=1, price=51))
    with holdings.ledger(original) as db:
        assert holdings.entries(db) == rows


def test_authenticated_ledger_backup(tmp_path):
    from data.ledger_backup import backup, restore

    original, vault, restored = [tmp_path / name for name in ("sample.db", "sample.tbvault", "new.db")]
    password = "演练口令-only-for-test"
    with holdings.ledger(original, writing=True) as db:
        holdings.record(db, Entry(symbol="GOOGL", day="2025-02-03", revision=0,
                                  kind="opening", quantity=10, price=50))
        db.execute("""INSERT INTO manual_reviews
                   (symbol, day, fields, quantity, basis, realized, first_entry)
                   VALUES ('GOOGL','2025-02-03','{"reason":"private note"}','10','500','0',1)""")
        db.execute("CREATE TABLE unrelated(private_data TEXT)")
        expected = holdings.entries(db), holdings.review_history(db, "2025-02-03")
    with pytest.raises(ValueError):
        backup(original, vault, "short")
    backup(original, vault, password)
    blob = vault.read_bytes()
    assert b"GOOGL" not in blob and b"private note" not in blob
    if os.name == "nt":
        # Windows exposes permissions through ACLs, not POSIX mode bits.
        check = """
        $ErrorActionPreference = 'Stop'
        $rules = [System.IO.File]::GetAccessControl($env:TEST_VAULT).GetAccessRules(
            $true, $true, [System.Security.Principal.SecurityIdentifier])
        $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
        if ($rules.Count -ne 1 -or $rules[0].IdentityReference -ne $user) { exit 1 }
        """
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", check],
                       env=dict(os.environ, TEST_VAULT=str(vault)), check=True)
    else:
        assert vault.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        backup(original, vault, password)
    with pytest.raises(ValueError):
        restore(vault, restored, "different password")
    assert not restored.exists()
    vault.write_bytes(blob[:-1] + bytes([blob[-1] ^ 1]))
    with pytest.raises(ValueError):
        restore(vault, restored, password)
    assert not restored.exists()
    vault.write_bytes(blob)
    with pytest.raises(FileExistsError):
        restore(vault, original, password)
    restore(vault, restored, password)
    with holdings.ledger(restored) as db:
        assert (holdings.entries(db), holdings.review_history(db, "2025-02-03")) == expected
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='unrelated'").fetchone() is None
        assert holdings.balances(holdings.entries(db))["GOOGL"]["basis"] == 500
