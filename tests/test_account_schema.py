"""Migration and logical restore checks using only disposable books."""
import sqlite3

import pytest

from data import account_ledger as ledger, account_origins, account_schema as schema, ledger_backup


@pytest.mark.parametrize("version", range(1, schema.LATEST + 1))
@pytest.mark.parametrize("origins", [False, True])
def test_restore_exact_schema_without_advancing_the_book(tmp_path, version, origins):
    path = tmp_path / "source.pios.db"
    with ledger.transaction(path, create=True) as db:
        ledger.register(db, "test", "sample")
        schema.upgrade(db, version)
        if origins:
            account_origins.initialize(db)
        snapshot = ledger_backup._snapshot(db, ledger_backup._check_accounts(db))
    before = path.read_bytes()
    with ledger.transaction(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == version
        assert tuple(snapshot) == tuple(schema.columns(version, origins=origins))
    assert path.read_bytes() == before
    target = tmp_path / "restored.pios.db"
    with ledger.transaction(target, create=True) as db:
        ledger_backup._restore_snapshot(db, snapshot, accounts=True)
    assert ledger_backup.compare_accounts(path, target) == dict(
        restored_version=version, current_version=version, reordered=False, changes={})


@pytest.mark.parametrize("fault", ["gap", "unknown", "batch", "incomplete_origins", "missing_columns"])
def test_reject_inconsistent_backup_before_optional_ddl(tmp_path, fault):
    snapshot = {name: dict(columns=list(fields), rows=[]) for name, fields in schema.columns(11).items()}
    if fault == "gap":
        del snapshot["pios_sim_checks"]
    elif fault == "unknown":
        snapshot["extra"] = dict(columns=["id"], rows=[])
    elif fault == "batch":
        snapshot["pios_sim_plans"]["columns"].remove("batch")
    elif fault == "incomplete_origins":
        snapshot["pios_origins"] = dict(columns=list(account_origins.COLUMNS["pios_origins"]), rows=[])
    else:
        del snapshot["pios_accounts"]["columns"]
    with ledger.transaction(tmp_path / "target.pios.db", create=True) as db:
        with pytest.raises(ValueError, match="结构不兼容"):
            ledger_backup._restore_snapshot(db, snapshot, accounts=True)
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert ledger_backup._check_accounts(db) == ("pios_accounts", "pios_entries")


def test_rollback_interrupted_migration_and_retry(tmp_path):
    path = tmp_path / "book.pios.db"
    with ledger.transaction(path, create=True) as db:
        ledger.enable_opportunity_reviews(db)
    before = path.read_bytes()

    def deny(action, table, *args):
        if action == sqlite3.SQLITE_DROP_TABLE and table == "old_events":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with pytest.raises(sqlite3.DatabaseError):
        with ledger.transaction(path, write=True) as db:
            db.set_authorizer(deny)
            ledger.enable_journal(db)
    assert path.read_bytes() == before
    with ledger.transaction(path, write=True) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 8
        ledger.enable_journal(db)
        ledger.enable_funds(db)
        assert db.execute("PRAGMA user_version").fetchone()[0] == 11
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
