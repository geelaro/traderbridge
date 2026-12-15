"""R01B rehearsal using only disposable SQLite files and synthetic manual entries."""

import sqlite3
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
