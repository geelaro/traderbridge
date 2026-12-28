import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from data import reconciliation as sync
from scripts import reconcile as cli


@pytest.fixture
def local(tmp_path, monkeypatch):
    pytest.importorskip("pios_core")
    monkeypatch.setattr(cli, "_now", lambda: 130)
    db = tmp_path/"test.recon.db"
    source = tmp_path/"opening.json"
    scope = dict(source="fixture", account="A", currency="USD")
    source.write_text(json.dumps(dict(scope, as_of=100, positions=[])))
    assert cli.main(["init", str(db), str(source)]) == 0
    batch = dict(scope, as_of=125, positions=[dict(symbol="GOOGL", quantity="2")],
                 previous="", cursor="p1", complete=True,
                 fills=[dict(reference="f1", version=1, symbol="GOOGL", at=110,
                             side="buy", quantity="2", price="50", fee="0.1")])
    return db, source, batch


def test_offline_cli(local, capsys):
    db, source, batch = local
    command = ["check", str(db), str(source), "--max-age", "10"]
    capsys.readouterr()
    source.write_text(json.dumps(dict(batch, positions=[])))
    assert cli.main(command) == 1
    assert json.loads(capsys.readouterr().out)["gaps"] == [["GOOGL", "2.000000", "0.000000"]]
    assert cli.main(["status", str(db)]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["last_result"] == "mismatch" and status["cursor"] == ""
    original = json.dumps(batch)
    source.write_text(original)
    assert cli.main(command) == 0
    assert json.loads(capsys.readouterr().out)["matched"]
    assert cli.main(["verify", str(db)]) == 0
    assert json.loads(capsys.readouterr().out)["revisions"] == 1
    with pytest.raises(SystemExit) as error:
        cli.main(command)
    assert error.value.code == 2 and source.read_text() == original
    assert "status" in capsys.readouterr().err
    assert sync.status(db)["batches"] == 1


def test_invalid_file_never_advances(local, capsys):
    db, source, batch = local
    for bad in [dict(batch, complete=False), dict(batch, cursor=" "), dict(batch, account="B"),
                dict(batch, as_of=101), dict(batch, positions=[dict(quantity=2, symbol="GOOGL")]),
                dict(batch, secret="do-not-log"), dict(batch, fills=[dict(batch["fills"][0], version=True)]),
                '{"secret":"do-not-log","secret":1}']:
        source.write_text(bad if isinstance(bad, str) else json.dumps(bad))
        with pytest.raises(SystemExit) as error:
            cli.main(["check", str(db), str(source), "--max-age", "10"])
        assert error.value.code == 2 and "do-not-log" not in capsys.readouterr().err
        assert sync.status(db)["cursor"] == ""


def test_concurrent_snapshot_keeps_one_checkpoint(local):
    db, _, batch = local
    page = cli.Batch.model_validate(batch).page()
    barrier = Barrier(2)

    def read(*_):
        barrier.wait(timeout=5)
        return page

    def worker(_):
        try:
            return sync.advance(db, page.scope, lambda _: True, read, cli._now, 10)["accepted"]
        except ValueError as exc:
            assert "进度已变化" in str(exc)
            return 0

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(worker, range(2))) == [0, 1]
    assert sync.verify(db) == dict(cursor="p1", batches=1, revisions=1)


def _trade(ref="f1", **changes):
    return dict(dict(external_id=ref, day="1970-01-01", line=1, symbol="GOOGL",
                     kind="buy", quantity="2", price="50", fee="0.10"), **changes)


@pytest.fixture
def staged(local, capsys):
    from data import account_ledger as ledger

    db, source, batch = local
    source.write_text(json.dumps(batch))
    assert cli.main(["check", str(db), str(source), "--max-age", "10"]) == 0
    book = db.with_name("test.pios.db")
    with ledger.transaction(book, create=True) as conn:
        account = ledger.register(conn, "manual", "A")
        other = ledger.register(conn, "manual", "B")
        ledger.insert(conn, other, [_trade(quantity="999")])
        cancelled = ledger.insert(conn, account, [_trade(price="100")])
        ledger.undo(conn, account, cancelled)
        ledger.insert(conn, account, [_trade(), _trade("cn", symbol="510300", line=2),
                                      _trade("later", day="1970-01-02", line=3)])
    capsys.readouterr()
    return db, book, account, source, batch


def test_compare_by_account_day_and_currency(staged, capsys):
    db, book, _, _, _ = staged
    before = db.read_bytes(), book.read_bytes()
    args = ["compare", str(db), str(book), "--alias", "A", "--timezone", "UTC"]
    assert cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["matched"] and result["excluded_currency_rows"] == 1
    assert result["warnings"] and result["end"] == "1970-01-01"
    assert cli.main(args[:-1]+["America/New_York"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["end"] == "1969-12-31"
    assert result["closing_gaps"] == [["GOOGL", "2.000000", "0.000000"]]
    assert result["fill_gaps"][0]["ledger"] is None
    assert before == (db.read_bytes(), book.read_bytes())


def test_equal_positions_do_not_hide_trade_gaps(staged, capsys):
    from data import account_ledger as ledger
    db, book, account, source, batch = staged
    correction = dict(batch["fills"][0], version=2, fee="0.25", price="51")
    source.write_text(json.dumps(dict(batch, previous="p1", cursor="p2", as_of=129, fills=[correction])))
    args = ["check", str(db), str(source), "--max-age", "10"]
    assert cli.main(args) == 0
    source.write_text(json.dumps(dict(batch, previous="p2", cursor="p3", as_of=130, positions=[], fills=[])))
    assert cli.main(args) == 1
    with ledger.transaction(book, write=True) as conn:
        ledger.insert(conn, account, [_trade("extra1"), _trade("extra2", kind="sell", line=2)])
    capsys.readouterr()
    assert cli.main(["compare", str(db), str(book), "--alias", "A", "--timezone", "UTC"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["cursor"] == "p2" and len(report["warnings"]) == 2
    assert not report["opening_gaps"] and not report["closing_gaps"]
    extra1, extra2, changed = report["fill_gaps"]
    assert extra1["source"] is None and extra2["source"] is None
    assert changed["source_version"] == 2 and changed["fields"] == ["price", "fee"]
    assert changed["ledger"]["price"] == "50" and changed["source"]["price"] == "51"


def test_compare_rejects_incompatible_inputs(staged, monkeypatch):
    from data import account_ledger as ledger
    from data.ledger_comparison import compare
    db, book, account, _, _ = staged
    with pytest.raises(ValueError, match="别名"):
        compare(db, book, "missing", "UTC")
    with pytest.raises(ValueError, match="时区"):
        compare(db, book, "A", "Not/A_Timezone")
    with monkeypatch.context() as patch:
        patch.setattr(sync, "_core", lambda: object())
        with pytest.raises(RuntimeError, match="0.11.0"):
            compare(db, book, "A", "UTC")
    with ledger.transaction(book, write=True) as conn:
        ledger.insert(conn, account, [_trade("split", kind="split", price="0", fee="0")])
    with pytest.raises(ValueError, match="拆股"):
        compare(db, book, "A", "UTC")


def test_opening_gap_even_if_closing_balances_match(staged):
    from data import account_ledger as ledger
    from data.ledger_comparison import compare
    db, book, _, _, _ = staged
    with ledger.transaction(book, write=True) as conn:
        key = ledger.register(conn, "manual", "C")
        ledger.insert(conn, key, [_trade("initial", kind="opening", fee="0")])
    report = compare(db, book, "C", "UTC")
    assert not report["matched"] and report["opening_gaps"] == [("GOOGL", "0.000000", "2.000000")]
    assert not report["closing_gaps"] and report["fill_gaps"][0]["ledger"] is None


def test_documented_snapshots_match_imported_manual_book(tmp_path, monkeypatch, capsys):
    pytest.importorskip("pios_core")
    from pathlib import Path
    from api.schemas.accounts import ImportFile, Registration
    from api.services import accounts, local_actions

    samples = Path(__file__).resolve().parents[1]/"docs"/"pios"/"r13"
    config = tmp_path/"watchlist.toml"
    config.write_text('[[watchlist]]\nsymbol="GOOGL"\n')
    monkeypatch.setattr(local_actions, "WATCHLIST", config)
    monkeypatch.setattr(cli, "_now", lambda: 1767628801)
    db, book = tmp_path/"demo.recon.db", tmp_path/"sample.pios.db"
    key = accounts.register(book, Registration(broker="OTHER", alias="test-A"))["id"]
    data = ImportFile(text=(samples/"ledger.csv").read_text(encoding="utf-8"))
    token = accounts.preview(book, key, data)["token"]
    accounts.confirm(book, key, token)
    before = book.read_bytes()
    assert cli.main(["init", str(db), str(samples/"opening.json")]) == 0
    command = ["compare", str(db), str(book), "--alias", "test-A", "--timezone", "America/New_York"]
    for batch, expected in [("batch", 1), ("correction", 0)]:
        assert cli.main(["check", str(db), str(samples/(batch+".json")), "--max-age", "7200"]) == 0
        capsys.readouterr()
        assert cli.main(command) == expected
        report = json.loads(capsys.readouterr().out)
        assert not report["opening_gaps"]
        if expected:
            assert report["closing_gaps"] == [["GOOGL", "12.000000", "13.000000"]]
            assert report["fill_gaps"][0]["fields"] == ["quantity"]
        else:
            assert report["matched"] and report["cursor"] == "batch-2"
    assert book.read_bytes() == before


def test_pre_window_split_preserves_exact_quantity(staged):
    from data import account_ledger as ledger
    from data.ledger_comparison import compare

    db, book, account, _, _ = staged
    with ledger.transaction(book, write=True) as conn:
        new = ledger.register(conn, "OTHER", "split")
        ledger.insert(conn, new, [
            _trade("initial", day="1969-12-29", kind="opening", quantity="1.000000", fee="0"),
            _trade("adjust", day="1969-12-30", kind="split", quantity="2.000000", fee="0", price="0", line=2),
        ])
    result = compare(db, book, "split", "UTC")
    assert result["opening_gaps"] == [("GOOGL", "0.000000", "2.000000")]
    assert not result["closing_gaps"]


def test_history_excludes_later_corrections(staged, capsys):
    db, book, _, source, batch = staged
    original = batch["fills"][0]
    for index, fee in [(2, "1"), (3, "0.10")]:
        row = dict(original, version=index, fee=fee)
        source.write_text(json.dumps(dict(batch, previous=f"p{index-1}", cursor=f"p{index}",
                                          as_of=125+index, fills=[row])))
        assert cli.main(["check", str(db), str(source), "--max-age", "10"]) == 0
    capsys.readouterr()
    before = db.read_bytes(), book.read_bytes()
    args = ["compare", str(db), str(book), "--alias", "A", "--timezone", "UTC"]
    assert cli.main(args+["--history"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["first_mismatch"] == "p2" and report["latest_matched"]
    assert [r["matched"] for r in report["batches"]] == [True, False, True]
    assert cli.main(args+["--cursor", "p2"]) == 1
    prior = json.loads(capsys.readouterr().out)
    assert prior == report["batches"][1]
    assert prior["fill_gaps"][0]["source_version"] == 2
    assert prior["fill_gaps"][0]["fields"] == ["fee"]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == report["batches"][-1]
    for flags in [["--cursor", "missing"], ["--history", "--cursor", "p1"]]:
        with pytest.raises(SystemExit) as exc:
            cli.main(args+flags)
        assert exc.value.code == 2
    assert before == (db.read_bytes(), book.read_bytes())


def test_recurring_fill_gaps_are_separate_intervals(staged, capsys, monkeypatch):
    from data import ledger_comparison

    db, book, _, source, batch = staged
    original = batch["fills"][0]
    for i, price in enumerate(["49", "48", "50", "51"], start=2):
        revision = dict(original, version=i, price=price)
        source.write_text(json.dumps(dict(batch, previous=f"p{i-1}", cursor=f"p{i}",
                                          as_of=125+i, fills=[revision])))
        assert cli.main(["check", str(db), str(source), "--max-age", "10"]) == 0
    capsys.readouterr()
    from unittest.mock import Mock
    loader = Mock(wraps=ledger_comparison._local_rows)
    monkeypatch.setattr(ledger_comparison, "_local_rows", loader)
    assert cli.main(["compare", str(db), str(book), "--alias", "A", "--timezone", "UTC", "--history"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["fill_history"] == [
        dict(reference="f1", first="p2", last="p3", absent_from="p4"),
        dict(reference="f1", first="p5", last="p5", absent_from=None),
    ]
    assert not report["latest_matched"]
    loader.assert_called_once()


def test_history_uses_each_local_day_and_detects_missing_rows(staged, capsys, monkeypatch):
    db, book, _, source, batch = staged
    monkeypatch.setattr(cli, "_now", lambda: 86402)
    # The ledger fixture has an extra buy on day two. It must not affect day one.
    source.write_text(json.dumps(dict(batch, previous="p1", cursor="p2", as_of=86401, fills=[])))
    assert cli.main(["check", str(db), str(source), "--max-age", "10"]) == 0
    capsys.readouterr()
    args = ["compare", str(db), str(book), "--alias", "A", "--timezone", "UTC"]
    assert cli.main(args+["--history"]) == 1
    result = json.loads(capsys.readouterr().out)
    first, second = result["batches"]
    assert first["matched"] and not second["matched"]
    assert result["first_mismatch"] == "p2"
    assert result["fill_history"] == [dict(reference="later", first="p2", last="p2", absent_from=None)]
    assert cli.main(args+["--cursor", "p1"]) == 0
    assert json.loads(capsys.readouterr().out) == first


def test_status_lists_attempts_without_native_extension_or_trade_details(staged, capsys, monkeypatch):
    db, _, _, source, batch = staged
    source.write_text(json.dumps(dict(batch, cursor="p2", previous="p1", as_of=126, positions=[])))
    assert cli.main(["check", str(db), str(source), "--max-age", "10"]) == 1
    capsys.readouterr()
    before = db.read_bytes()
    monkeypatch.setattr(sync, "import_module", lambda _: pytest.fail("status loaded native code"))
    assert cli.main(["status", str(db), "--history"]) == 0
    output = capsys.readouterr().out
    assert "GOOGL" not in output and "f1" not in output
    result = json.loads(output)
    assert result["checkpoints"] == [dict(cursor="p1", as_of=125, duplicates=0)]
    assert [(r["previous"], r["result"]) for r in result["attempts"]] == [("", "matched"), ("p1", "mismatch")]
    assert cli.main(["status", str(db)]) == 0
    assert "attempts" not in json.loads(capsys.readouterr().out)
    assert before == db.read_bytes()


def test_snapshot_ledger_replays_undo_and_reentry_within_day(staged, capsys, monkeypatch):
    from unittest.mock import Mock
    from data import account_ledger, ledger_comparison

    db, book, account, source, batch = staged
    with account_ledger.transaction(book, write=True) as conn:
        conn.execute("UPDATE pios_accounts SET created_at=datetime(99,'unixepoch') WHERE id=?", (account,))
        conn.execute("""UPDATE pios_entries SET
            created_at=datetime(CASE WHEN undone_at IS NULL THEN 128 ELSE 125 END,'unixepoch'),
            undone_at=CASE WHEN undone_at IS NOT NULL THEN datetime(126,'unixepoch') END
            WHERE account_id=?""", (account,))
    for i in range(2, 5):
        source.write_text(json.dumps(dict(batch, previous=f"p{i-1}", cursor=f"p{i}", as_of=124+i, fills=[])))
        assert cli.main(["check", str(db), str(source), "--max-age", "10"]) == 0
    capsys.readouterr()
    before = db.read_bytes(), book.read_bytes()
    args = ["compare", str(db), str(book), "--alias", "A", "--timezone", "Asia/Shanghai"]
    assert cli.main(args+["--history"]) == 0
    assert all(b["ledger_cutoff"] is None for b in json.loads(capsys.readouterr().out)["batches"])
    loader = Mock(wraps=ledger_comparison._local_rows)
    monkeypatch.setattr(ledger_comparison, "_local_rows", loader)
    args += ["--ledger-at", "snapshot"]
    assert cli.main(args+["--history"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert loader.call_count == 3
    first, undone, unchanged, replaced = report["batches"]
    assert [b["ledger_cutoff"] for b in report["batches"]] == [125, 126, 127, 128]
    assert first["fill_gaps"][0]["ledger"]["price"] == "100"
    assert "当前账本" not in str(first["warnings"])
    assert undone["fill_gaps"][0]["ledger"] is None and undone["closing_gaps"]
    assert unchanged["fill_gaps"] == undone["fill_gaps"]
    assert replaced["matched"] and replaced["excluded_currency_rows"] == 1
    assert report["fill_history"] == [dict(reference="f1", first="p1", last="p3", absent_from="p4")]
    assert cli.main(args+["--cursor", "p1"]) == 1
    assert json.loads(capsys.readouterr().out) == first
    assert before == (db.read_bytes(), book.read_bytes())


def test_snapshot_ledger_rejects_unavailable_or_inconsistent_history(staged):
    from data import account_ledger, ledger_comparison

    db, book, account, _, _ = staged
    args = db, book, "A", "UTC"
    with pytest.raises(ValueError, match="尚未登记"):
        ledger_comparison.compare(*args, ledger_at="snapshot")
    for stamp, message in [("bad", "格式无效"), ("1970-01-01 00:00:00", "时间顺序异常")]:
        with account_ledger.transaction(book, write=True) as conn:
            conn.execute("UPDATE pios_entries SET undone_at=? WHERE account_id=? AND undone_at IS NOT NULL",
                         (stamp, account))
        with pytest.raises(ValueError, match=message):
            ledger_comparison.compare(*args, ledger_at="snapshot")
        assert ledger_comparison.compare(*args)["matched"]


def test_recorded_ledger_uses_success_time_but_keeps_source_trading_day(staged, capsys):
    import sqlite3
    from contextlib import closing
    from data import account_ledger, ledger_comparison

    db, book, account, source, batch = staged
    second = dict(batch, previous="p1", cursor="p2", as_of=129, fills=[])
    for positions, expected in [([], 1), (batch["positions"], 0)]:
        source.write_text(json.dumps(dict(second, positions=positions)))
        assert cli.main(["check", str(db), str(source), "--max-age", "10"]) == expected
    capsys.readouterr()
    with account_ledger.transaction(book, write=True) as conn:
        conn.execute("UPDATE pios_accounts SET created_at=datetime(86400,'unixepoch') WHERE id=?", (account,))
        conn.execute("""UPDATE pios_entries SET
            created_at=datetime(CASE WHEN undone_at IS NULL THEN 86403 ELSE 86401 END,'unixepoch'),
            undone_at=CASE WHEN undone_at IS NOT NULL THEN datetime(86403,'unixepoch') END
            WHERE account_id=?""", (account,))
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE attempts SET recorded_at=datetime(86400+id,'unixepoch')")
    before = db.read_bytes(), book.read_bytes()
    args = ["compare", str(db), str(book), "--alias", "A", "--timezone", "UTC", "--ledger-at", "recorded"]
    assert cli.main(args+["--history"]) == 1
    first, second = json.loads(capsys.readouterr().out)["batches"]
    assert first["ledger_cutoff"] == 86401 and first["fill_gaps"][0]["fields"] == ["price"]
    assert second["ledger_cutoff"] == 86403 and second["matched"]
    assert second["end"] == "1970-01-01" and second["ledger_at"] == "recorded"
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == second
    assert before == (db.read_bytes(), book.read_bytes())
    for stamp, message in [("bad", "格式无效"), ("1970-01-01 01:00:00", "上一批成功时间")]:
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE attempts SET recorded_at=? WHERE id=3", (stamp,))
        with pytest.raises(ValueError, match=message):
            ledger_comparison.compare(db, book, "A", "UTC", ledger_at="recorded")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE attempts SET previous='' WHERE id=3")
    with pytest.raises(ValueError, match="前序游标"):
        sync.verify(db)


def test_receipt_checks_original_duplicates_without_replaying_write(local, capsys, monkeypatch):
    db, source, batch = local
    check = ["check", str(db), str(source), "--max-age", "10"]
    receipt = ["receipt", str(db), str(source)]
    original = dict(batch, fills=batch["fills"] * 2)
    source.write_text(json.dumps(original))
    capsys.readouterr()
    assert cli.main(receipt) == 1
    assert json.loads(capsys.readouterr().out)["result"] == "not_found"
    assert cli.main(check) == 0
    source.write_text(json.dumps(dict(batch, previous="p1", cursor="p2", as_of=129, fills=[])))
    assert cli.main(check) == 0
    capsys.readouterr()
    monkeypatch.setattr(cli, "_now", lambda: 100000)
    before = db.read_bytes()
    source.write_text(json.dumps(original, indent=2, sort_keys=True))
    assert cli.main(receipt) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["result"] == "confirmed" and result["cursor"] == "p1"
    assert result["accepted"] == result["duplicates"] == 1 and result["recorded_at_utc"]
    for altered in [batch, dict(original, as_of=124), dict(original, positions=[]),
                    dict(original, fills=batch["fills"]+[dict(batch["fills"][0], price="50.0")])]:
        source.write_text(json.dumps(altered))
        assert cli.main(receipt) == 1
        assert json.loads(capsys.readouterr().out) == dict(cursor="p1", matched=False, result="conflict")
    source.write_text(json.dumps(dict(original, account="B")))
    with pytest.raises(SystemExit) as exc:
        cli.main(receipt)
    assert exc.value.code == 2
    assert before == db.read_bytes()


def test_receipts_upgrade_legacy_only_on_success(staged, capsys):
    from contextlib import closing
    import sqlite3

    db, _, _, source, batch = staged
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE old AS SELECT id,cursor,as_of,positions,accepted,duplicates FROM pages")
        conn.execute("DROP TABLE pages")
        conn.execute("CREATE TABLE pages(id INTEGER PRIMARY KEY,cursor TEXT UNIQUE,as_of INTEGER,"
                     "positions TEXT,accepted TEXT,duplicates INTEGER)")
        conn.execute("INSERT INTO pages SELECT * FROM old")
        conn.execute("DROP TABLE old")
    receipt = ["receipt", str(db), str(source)]
    check = ["check", str(db), str(source), "--max-age", "10"]
    before = db.read_bytes()
    with pytest.raises(SystemExit) as exc:
        cli.main(receipt)
    assert exc.value.code == 2 and "人工核对" in capsys.readouterr().err
    assert before == db.read_bytes()
    next_batch = dict(batch, previous="p1", cursor="p2", as_of=129, fills=[])
    source.write_text(json.dumps(dict(next_batch, positions=[])))
    assert cli.main(check) == 1
    with closing(sqlite3.connect(db)) as conn:
        assert not sync._has_receipts(conn)
    source.write_text(json.dumps(next_batch))
    assert cli.main(check) == 0
    assert cli.main(receipt) == 0
    source.write_text(json.dumps(batch))
    with pytest.raises(SystemExit) as exc:
        cli.main(receipt)
    assert exc.value.code == 2 and "人工核对" in capsys.readouterr().err
    assert sync.verify(db)["batches"] == 2


def test_resume_stops_at_gap_then_recovers_without_duplicate_writes(local, capsys):
    db, source, first = local
    second = dict(first, previous="p1", cursor="p2", as_of=128, fills=[])
    correction = source.with_name("correction.json")
    source.write_text(json.dumps(first))
    correction.write_text(json.dumps(dict(second, positions=[])))
    cmd = ["resume", str(db), str(source), str(correction), "--max-age", "10"]
    capsys.readouterr()
    assert cli.main(cmd[:-2] + [str(source.with_name("unread.json"))] + cmd[-2:]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["saved"] == 1 and result["cursor"] == "p1" and result["gaps"]
    correction.write_text(json.dumps(second))
    # A saved first batch may be outside the freshness window, but a new one may not.
    cmd[-1] = "1"
    with pytest.raises(SystemExit):
        cli.main(cmd)
    assert "过期" in capsys.readouterr().err
    cmd[-1] = "2"
    assert cli.main(cmd) == 0
    assert json.loads(capsys.readouterr().out) == dict(
        saved=1, skipped=1, matched=True, cursor="p2", gaps=[])
    before = db.read_bytes()
    assert cli.main(cmd) == 0
    assert json.loads(capsys.readouterr().out)["skipped"] == 2
    assert db.read_bytes() == before
    assert sync.verify(db) == dict(batches=2, revisions=1, cursor="p2")


def test_resume_rejects_fork_and_altered_original(local, capsys):
    db, source, first = local
    source.write_text(json.dumps(first))
    cmd = ["resume", str(db), str(source), "--max-age", "10"]
    assert cli.main(cmd) == 0
    before = db.read_bytes()
    for change, message in [(dict(fills=first["fills"] * 2), "冲突"),
                            (dict(account="B"), "不一致")]:
        source.write_text(json.dumps(dict(first, **change)))
        with pytest.raises(SystemExit):
            cli.main(cmd)
        assert message in capsys.readouterr().err
        assert db.read_bytes() == before

    source.write_text(json.dumps(dict(first, cursor="p3", previous="p2")))
    with pytest.raises(SystemExit):
        cli.main(cmd)
    assert "不连续" in capsys.readouterr().err
    assert sync.status(db)["cursor"] == "p1"


def test_resume_revoked_between_files(local):
    db, _, batch = local
    first = cli.Batch.model_validate(batch).page()
    second = cli.Batch.model_validate(dict(batch, previous="p1", cursor="p2", as_of=129)).page()
    allowed = True

    def revoke():
        nonlocal allowed
        allowed = False
        return second

    with pytest.raises(PermissionError):
        sync.resume(db, first.scope, lambda _: allowed,
                    [lambda: first, revoke, lambda: pytest.fail("read after revoke")], lambda: 130, 10)
    assert sync.status(db)["cursor"] == "p1"


def test_resume_does_not_hold_lock_or_reapply_concurrent_commit(local):
    db, _, batch = local
    page = cli.Batch.model_validate(batch).page()

    def competing_read():
        sync.advance(db, page.scope, lambda _: True, lambda *_: page, lambda: 130, 10)
        return page

    with pytest.raises(ValueError, match="进度已变化"):
        sync.resume(db, page.scope, lambda _: True, [competing_read], lambda: 130, 10)
    assert sync.verify(db) == dict(batches=1, revisions=1, cursor="p1")


def test_resume_retries_source_only_and_preserves_history(local, monkeypatch, capsys):
    db, source, first = local
    second = source.with_name("next.json")
    second.write_text(json.dumps(dict(first, previous="p1", cursor="p2", as_of=129)))
    source.write_text(json.dumps(first))
    delays = []
    monkeypatch.setattr(sync.time, "sleep", delays.append)
    original = cli._load
    failures = {source: [TimeoutError], second: [ConnectionResetError, TimeoutError]}

    def flaky(path, model):
        if failures[path]:
            raise failures[path].pop(0)("private-identifier")
        return original(path, model)

    monkeypatch.setattr(cli, "_load", flaky)
    cmd = ["resume", str(db), str(source), str(second), "--max-age", "10", "--retries", "2"]
    capsys.readouterr()
    assert cli.main(cmd) == 0
    assert json.loads(capsys.readouterr().out)["saved"] == 2
    assert delays == [1, 1, 2]
    state = sync.status(db, history=True)
    assert [(a["previous"], a["result"]) for a in state["attempts"]] == [
        ("", "TimeoutError"), ("", "matched"), ("p1", "ConnectionResetError"),
        ("p1", "TimeoutError"), ("p1", "matched")]
    assert state["duplicates"] == 1 and "private-identifier" not in str(state)
    assert sync.verify(db) == dict(batches=2, revisions=1, cursor="p2")
    failures[source] = [TimeoutError]
    assert cli.main(cmd) == 0
    assert json.loads(capsys.readouterr().out)["skipped"] == 2
    assert sync.status(db)["last_success_utc"] == state["last_success_utc"]


def test_check_retry_budget_and_freshness(local, monkeypatch, capsys):
    db, source, first = local
    calls = []
    cmd = ["check", str(db), str(source), "--max-age", "5", "--retries", "1"]

    def fail(*_):
        calls.append(1)
        raise TimeoutError("private-failure")

    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    monkeypatch.setattr(cli, "_load", fail)
    with pytest.raises(SystemExit):
        cli.main(cmd)
    assert len(calls) == 2 and "private-failure" not in capsys.readouterr().err
    assert [a["result"] for a in sync.status(db, history=True)["attempts"]] == ["TimeoutError"]*2
    monkeypatch.setattr(cli, "_now", lambda: 131)
    monkeypatch.setattr(cli, "_load", lambda *args: cli.Batch.model_validate(first))
    with pytest.raises(SystemExit):
        cli.main(cmd)
    assert "过期" in capsys.readouterr().err
    assert sync.status(db)["batches"] == 0
    with pytest.raises(SystemExit):
        cli.main(cmd[:-1]+["4"])


def test_resume_revoked_during_backoff_and_missing_file(local, monkeypatch):
    db, source, first = local
    scope = cli.Batch.model_validate(first).scope()
    grant = [True]
    reads = []

    def fail():
        reads.append(1)
        raise TimeoutError

    monkeypatch.setattr(sync.time, "sleep", lambda _: grant.clear())
    with pytest.raises(PermissionError):
        sync.resume(db, scope, lambda _: bool(grant), [fail], lambda: 130, 10, retries=3)
    assert reads == [1]
    with pytest.raises(SystemExit):
        cli.main(["resume", str(db), str(source.with_name("absent.json")), "--max-age", "10", "--retries", "3"])
    state = sync.status(db, history=True)
    assert not state["cursor"]
    assert [a["result"] for a in state["attempts"]] == [
        "TimeoutError", "PermissionError", "FileNotFoundError"]


def test_skip_saved_prefix_rechecks_progress(local):
    db, _, first = local
    page = cli.Batch.model_validate(first).page()
    later = cli.Batch.model_validate(dict(first, previous="p1", cursor="p2", as_of=129)).page()

    def save(candidate):
        sync.advance(db, page.scope, lambda _: True, lambda *_: candidate, lambda: 130, 10)

    save(page)

    def concurrent():
        save(later)
        return page

    with pytest.raises(ValueError, match="进度已变化"):
        sync.resume(db, page.scope, lambda _: True, [concurrent], lambda: 130, 10)
    assert sync.verify(db) == dict(batches=2, revisions=1, cursor="p2")


def test_manual_entry_during_outage_and_recovery_in_new_processes(tmp_path, monkeypatch):
    """A failed second read cannot block manual entry or duplicate it after restart."""
    import subprocess
    import sys
    from pathlib import Path
    from api.schemas.accounts import ImportFile, Registration
    from api.services import accounts, local_actions

    pytest.importorskip("pios_core")
    samples = Path(__file__).resolve().parents[1]/"docs"/"pios"/"r13"
    config = tmp_path/"watchlist.toml"
    config.write_text('[[watchlist]]\nsymbol="GOOGL"\n')
    monkeypatch.setattr(local_actions, "WATCHLIST", config)
    db, book = tmp_path/"outage.recon.db", tmp_path/"manual.pios.db"
    account = accounts.register(book, Registration(broker="OTHER", alias="test-A"))["id"]

    def process(action, *args, code=0):
        run = subprocess.run([sys.executable, "-X", "utf8", cli.__file__, action, db, *args],
                             capture_output=True, encoding="utf-8", timeout=30)
        assert run.returncode == code, run.stderr
        if code == 0:
            return json.loads(run.stdout)

    process("init", samples/"opening.json")
    pending = tmp_path/"pending.json"
    command = ("resume", samples/"batch.json", pending, "--max-age", "315360000", "--retries", "1")
    process(*command, code=2)
    failed = process("status", "--history")
    assert failed["cursor"] == "batch-1" and failed["last_result"] == "FileNotFoundError"
    assert failed["last_success_utc"] and failed["as_of"] == 1767625200

    data = ImportFile(text=(samples/"ledger.csv").read_text(encoding="utf-8"))
    accounts.confirm(book, account, accounts.preview(book, account, data)["token"])
    before = book.read_bytes()
    pending.write_bytes((samples/"correction.json").read_bytes())
    assert process(*command) == dict(cursor="batch-2", saved=1, skipped=1, gaps=[], matched=True)
    assert process(*command)["skipped"] == 2
    assert process("verify") == dict(batches=2, revisions=2, cursor="batch-2")
    assert process("status")["duplicates"] == 1
    assert process("compare", book, "--alias", "test-A", "--timezone", "America/New_York")["matched"]
    assert book.read_bytes() == before


@pytest.mark.parametrize("action", ["check", "resume"])
def test_file_grant_rechecked_across_page_read(local, monkeypatch, capsys, action):
    db, source, batch = local
    path = db.with_name("grant.json")
    grant = dict(source="fixture", account="A", currency="USD", access="read_only",
                 expires_at=131, enabled=True)
    source.write_text(json.dumps(batch))
    args = [action, str(db), str(source), "--max-age", "10", "--grant", str(path)]
    load = cli._load
    reads = []

    def revoke(file, model):
        value = load(file, model)
        if file == source:
            reads.append(file)
            path.write_text(json.dumps(dict(grant, enabled=False)))
        return value

    monkeypatch.setattr(cli, "_load", revoke)
    for override in (None, {"account": "private-other"}, {"access": "trade"},
                     {"expires_at": 130}, {"enabled": False}, {"currency": "EUR"}):
        if override:
            path.write_text(json.dumps(dict(grant, **override)))
        with pytest.raises(SystemExit) as error:
            cli.main(args)
        assert error.value.code == 2
        assert "private-other" not in capsys.readouterr().err
        assert not reads
    path.write_text(json.dumps(grant))
    with pytest.raises(SystemExit):
        cli.main(args)
    assert reads == [source] and sync.status(db)["cursor"] == ""
    monkeypatch.setattr(cli, "_load", load)
    path.write_text(json.dumps(grant))
    assert cli.main(args) == 0
    assert sync.status(db)["cursor"] == "p1"
