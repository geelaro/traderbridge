"""Query contracts for the assignment and review hot paths. Only temporary ledgers."""
import json

from data import account_ledger, account_origins, holdings, intraday


def test_overlap_query_preserves_revisions_and_skips_cancelled_rows(tmp_path):
    with account_ledger.transaction(tmp_path/"test.pios.db", create=True) as db:
        a, b, empty = [account_ledger.register(db, "IBKR", name) for name in ("A", "B", "C")]
        def trade(key, symbol="KO"):
            return dict(symbol=symbol, line=key, external_id=str(key), kind="buy", day="2025-01-01",
                        price="100", quantity="1", fee="0")

        account_ledger.insert(db, a, [trade(1), trade(2, "GOOGL")])
        old = account_ledger.insert(db, b, [trade(3)])
        account_ledger.undo(db, b, old)
        account_ledger.insert(db, b, [trade(4), trade(5)])
        for target in (a, b, empty):
            expected = holdings.revision(account_ledger.history(db, target))
            revision, overlaps = account_ledger.assignment_state(db, target, "KO")
            assert revision == expected
            assert overlaps == {a: ("A", [1]), b: ("B", [4, 5])}


def test_snapshot_reads_only_matching_manual_history(tmp_path):
    with holdings.ledger(tmp_path/"test.db", writing=True) as db:
        for symbol in ("KO", "GOOGL"):
            db.execute("""INSERT INTO manual_entries(symbol,day,kind,quantity,price,fee)
                          VALUES (?,'2025-01-01','buy','1','10','0')""", (symbol,))
            intraday.append(db, (symbol, "2025-01-01"), 0, 2, [])
        holdings.init_edits(db)
        db.execute("""INSERT INTO manual_entry_edits(entry_id,day,kind,quantity,price,fee)
                      VALUES (2,'2025-01-01','buy','1','11','0')""")
        assert holdings.entries(db, symbol="GOOGL") == [holdings.entries(db)[1]]
        assert holdings.entries(db, symbol="GOOGL")[0]["edit_count"] == 1
        assert list(intraday.selections(db, symbol="KO")) == [("KO", "2025-01-01")]


def test_review_decodes_only_latest_pair_per_account_and_day(tmp_path, monkeypatch):
    with account_ledger.transaction(tmp_path/"test.pios.db", create=True) as db:
        a, b = [account_ledger.register(db, "IBKR", name) for name in ("A", "B")]
        key = ("KO", "2025-01-01")
        for i in range(10):
            account_origins.save_pairs(db, a, key, i, [])
        account_origins.save_pairs(db, a, key, 10, None)
        account_origins.save_pairs(db, b, key, 0, [])
        account_origins.save_pairs(db, a, ("KO", "2025-01-02"), 0, [])
        decoded = []
        original = json.loads
        def count(raw):
            decoded.append(raw)
            return original(raw)
        monkeypatch.setattr(account_origins.json, "loads", count)
        _, pairs = account_origins.context(db, a, [], "2025-01-02")
        assert pairs == {key: (11, None), ("KO", "2025-01-02"): (1, [])}
        assert len(decoded) == 2
