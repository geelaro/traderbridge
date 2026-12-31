"""Migration and logical restore checks using only disposable books."""
import sqlite3
from contextlib import closing

import pytest

from data import account_ledger as ledger, account_origins, account_schema as schema, ledger_backup
from data.account_validation import validate_book


@pytest.mark.parametrize("version", range(1, schema.LATEST + 1))
@pytest.mark.parametrize("origins", [False, True])
def test_restore_exact_schema_without_advancing_the_book(tmp_path, version, origins):
    path = tmp_path / "source.pios.db"
    with ledger.transaction(path, create=True) as db:
        ledger.register(db, "test", "sample")
        schema.upgrade(db, version)
        if origins:
            account_origins.initialize(db)
        snapshot = ledger_backup._snapshot(db, validate_book(db))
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
        assert validate_book(db) == ("pios_accounts", "pios_entries")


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


def _seed_plans(db, count):
    wealth = ledger.save_wealth(db, "{}", "{}")
    budget = ledger.save_budget(db, wealth, '{"wealth_version": 1}')
    for i in range(count):
        account = ledger.register(db, "test", f"account-{i}")
        action = dict(asset_id=f"asset-{i}", horizon="medium", previous=0, status="approved", reservation=i+1)
        decision = ledger.append_decision(db, dict(action=action, wealth_version=wealth,
                                                   budget_version=budget), "now")
        terms = dict(asset_id=action["asset_id"], horizon=action["horizon"], account_id=account, decision_id=decision)
        key = ledger.save_sim_plan(db, dict(terms=terms, reservation_id=i+1), "now")
        ledger.save_sim_check(db, key, dict(status="waiting"), "now")


def test_validation_query_count_is_independent_of_accounts_and_plans(tmp_path):
    counts = []
    for count in (1, 50):
        with ledger.transaction(tmp_path / f"test-{count}.pios.db", create=True) as db:
            _seed_plans(db, count)
            queries = []
            db.set_trace_callback(queries.append)
            validate_book(db)
            counts.append(len(queries))
    assert counts[0] == counts[1]


def test_mismatched_reservation_blocks_backup_and_restore(tmp_path):
    source = tmp_path / "source.pios.db"
    with ledger.transaction(source, create=True) as db:
        _seed_plans(db, 1)
        db.execute("""UPDATE pios_sim_plans SET snapshot=replace(snapshot,
                      '"reservation_id": 1', '"reservation_id": 2')""")
        snapshot = ledger_backup._snapshot(db, schema.columns(6))
    vault = tmp_path / "bad.vault"
    with pytest.raises(ValueError, match="批准预算"):
        ledger_backup.backup(source, vault, "disposable-test-password", accounts=True)
    assert not vault.exists()
    with pytest.raises(ValueError, match="批准预算"):
        ledger_backup._verify_account_snapshot(snapshot)


def test_unknown_target_cannot_advance_schema(tmp_path):
    with ledger.transaction(tmp_path / "test.pios.db", create=True) as db:
        with pytest.raises(ValueError, match="兼容"):
            schema.upgrade(db, schema.LATEST + 1)
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1


@pytest.mark.parametrize(("corruption", "reason"), [
    ("UPDATE pios_wealth SET plan='[]'", "财富战略"),
    ("UPDATE pios_budgets SET snapshot='{}'", "预算引用"),
])
def test_validation_catches_corrupt_financial_versions(tmp_path, corruption, reason):
    with ledger.transaction(tmp_path / "test.pios.db", create=True) as db:
        _seed_plans(db, 1)
        db.execute(corruption)
        with pytest.raises(ValueError, match=reason):
            validate_book(db)


def test_unrelated_broken_foreign_key_rolls_back_table_rebuild(tmp_path):
    path = tmp_path / "test.pios.db"
    with ledger.transaction(path, create=True) as db:
        _seed_plans(db, 1)
        ledger.enable_stress(db)
    # Simulate a damaged legacy book written with foreign keys disabled.
    with closing(sqlite3.connect(path)) as legacy, legacy:
        legacy.execute("PRAGMA foreign_keys=OFF")
        legacy.execute("UPDATE pios_budgets SET wealth_id=999")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="引用不完整"):
        with ledger.transaction(path, write=True) as db:
            ledger.enable_multi(db)
    assert path.read_bytes() == before
