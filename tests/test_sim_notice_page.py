import pytest

from data import account_ledger as ledger


def seed(db):
    account = ledger.register(db, "test", "demo")
    ledger.enable_sim_plans(db)
    stamp = "2026-01-05T08:30:00+08:00"
    for key in (1, 2):
        db.execute("INSERT INTO pios_decisions VALUES (?, 'sample','long',?,'{}',?)", (key, key, stamp))
        db.execute("INSERT INTO pios_sim_plans VALUES (?,?,?,'{}',?)", (key, key, account, stamp))
    for key in (1, 2, 1, 1, 2, 1):
        ledger.save_sim_check(db, key, {}, stamp)


def test_page_reads_only_one_predecessor_per_touched_plan(tmp_path):
    path = tmp_path / "test.db"
    with ledger.transaction(path, create=True) as db:
        assert ledger.sim_notice_page(db, 0, None, 2) == (0, 0, {})
        seed(db)
        # Rows outside the page and predecessor set must not be decoded.
        db.execute("UPDATE pios_sim_checks SET snapshot='bad' WHERE id IN (1,6)")
    before = path.read_bytes()
    with ledger.transaction(path) as db:
        cursor, through, groups = ledger.sim_notice_page(db, 3, None, 2)
        assert (cursor, through) == (5, 6)
        assert {p: [r["id"] for r in rows] for p, rows in groups.items()} == {1: [3, 4], 2: [2, 5]}
        assert ledger.sim_notice_page(db, 5, 5, 2) == (5, 5, {})
        assert ledger.sim_notice_page(db, 3, 2, 2) is None
        assert ledger.sim_notice_page(db, 0, 9, 2) is None
        with pytest.raises(ValueError):
            ledger.sim_notice_page(db, 5, None, 1)
    assert before == path.read_bytes()
