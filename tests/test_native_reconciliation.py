"""One USD synthetic account. Reference IDs are scoped by the caller."""
import pytest


def test_incremental_replay_and_conflicts():
    core = pytest.importorskip("pios_core")
    a = ("fill-1", 1, "GOOGL", 101, "buy", "2", "100", "0.1")
    b = ("fill-2", 1, "GOOGL", 102, "sell", "1.5", "110", "0.1")
    args = dict(opening=[("GOOGL", "1")], snapshot=[("GOOGL", "1.5")], history=[a], since=100, as_of=102)
    assert core.reconcile_fills(**args, batch=[b, b, (*a[:5], "2.0", "100.00", "0.10")]) == ([0], 2, [])
    assert core.reconcile_fills(**args, batch=[b, (a[0], 2, *a[2:5], "3", *a[6:])]) == (
        [0, 1], 0, [("GOOGL", "2.500000", "1.500000")])
    for invalid in [(*a[:-1], "0.2"), (a[0], 3, *a[2:]), (*b[:3], 103, *b[4:]),
                    (*b[:4], "cancel", *b[5:]), (*b[:5], "-1", *b[6:])]:
        with pytest.raises(ValueError):
            core.reconcile_fills(**args, batch=[invalid])


def test_timeout_restart_correction_and_revocation(tmp_path):
    pytest.importorskip("pios_core")
    import sqlite3
    from dataclasses import replace
    from data.reconciliation import Scope, Page, initialize, advance

    path = tmp_path/"isolated.db"
    scope = Scope("fixture", "A", "USD")
    initialize(path, scope, 100, [("GOOGL", "1")])
    with pytest.raises(FileExistsError):
        initialize(path, scope, 100, [])
    fill = ("f1", 1, "GOOGL", 110, "buy", "2", "100", "0.1")
    first = Page(scope, "", "a", 120, True, (("GOOGL", "3"),), (fill,))
    reads = []
    allowed = True

    def attempt(page):
        def read(key, cursor):
            nonlocal allowed
            reads.append(cursor)
            if page == "timeout":
                raise TimeoutError("private")
            if page == "revoke":
                allowed = False
                return first
            return page
        return advance(path, scope, lambda key: allowed and key == scope, read, lambda: 130, 15)

    with pytest.raises(TimeoutError):
        attempt("timeout")
    for invalid in [replace(first, complete=False), replace(first, as_of=112),
                    replace(first, scope=Scope("fixture", "B", "USD"))]:
        with pytest.raises(ValueError):
            attempt(invalid)
    assert attempt(replace(first, positions=()))["gaps"] == [("GOOGL", "3.000000", "0.000000")]
    assert attempt(first)["accepted"] == 1
    correction = (fill[0], 2, *fill[2:5], "3", *fill[6:])
    second = Page(scope, "a", "b", 130, True, (("GOOGL", "4"),), (fill, correction, correction))
    assert attempt(second) == dict(cursor="b", gaps=[], accepted=1, duplicates=2)
    with pytest.raises(ValueError):
        attempt(second)
    with pytest.raises(PermissionError):
        attempt("revoke")
    length = len(reads)
    with pytest.raises(PermissionError):
        attempt(first)
    assert len(reads) == length and reads[-1] == "b"
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT cursor FROM pages ORDER BY id").fetchall() == [("a",), ("b",)]
        results = [r[0] for r in db.execute("SELECT result FROM attempts")]
        assert results.count("matched") == 2 and "TimeoutError" in results and "mismatch" in results


def test_offline_status_and_history_replay(tmp_path, monkeypatch):
    pytest.importorskip("pios_core")
    import sqlite3
    from data import reconciliation as sync

    path = tmp_path/"staged.db"
    scope = sync.Scope("fixture", "A", "USD")
    for opening in [[("A", "-1")], [("A", "1"), ("A", "1")], [(" ", "2")]]:
        with pytest.raises(ValueError):
            sync.initialize(path, scope, 1, opening)
        assert not path.exists()
    sync.initialize(path, scope, 1, [])
    assert sync.status(path)["as_of"] is None
    fill = ("f1", 1, "A", 2, "buy", "1", "3", "0")

    def run(page):
        return sync.advance(path, scope, lambda _: True, lambda *_: page, lambda: 10, 10)

    run(sync.Page(scope, "", "1", 2, True, (("A", "1"),), (fill, fill)))
    run(sync.Page(scope, "1", "2", 3, True, (("A", "2"),), (("f1", 2, "A", 2, "buy", "2", "3", "0"),)))
    run(sync.Page(scope, "2", "3", 4, True, (), ()))
    before = path.read_bytes()
    assert sync.verify(path) == dict(cursor="2", revisions=2, batches=2)
    with monkeypatch.context() as patch:
        patch.setattr(sync, "import_module", lambda _: None)
        info = sync.status(path)
        assert info["last_result"] == "mismatch" and info["as_of"] == 3 and info["duplicates"] == 1
        assert info["last_success_utc"]
        with pytest.raises(RuntimeError):
            sync.verify(path)
    assert before == path.read_bytes()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE pages SET positions='[]' WHERE id=1")
    with pytest.raises(ValueError, match="第 1 批"):
        sync.verify(path)


def test_compare_contract():
    core = pytest.importorskip("pios_core")
    assert core.compare_positions([("A", "1.00")], [("A", "1"), ("B", "2")]) == [
        ("B", "0.000000", "2.000000")]
    row = ("f", 1, "GOOGL", 1, "buy", "1", "20", "0.01")
    correction = ("f", 2, "AMZN", 2, "sell", "2", "21", "0")
    assert core.compare_fills([row], [(*row[:5], "1.000", "20.00", "0.010")]) == []
    assert core.compare_fills([row, correction], [row]) == [
        (1, 0, ["symbol", "day", "side", "quantity", "price", "fee"])]
    assert core.compare_fills([row], []) == [(0, None, [])]
    with pytest.raises(ValueError):
        core.compare_positions([("A", "0.0000001")], [])


def test_advance_rejects_corrupt_history_before_read_and_concurrent_edit(tmp_path):
    pytest.importorskip("pios_core")
    from contextlib import closing
    import sqlite3
    from data import reconciliation as sync

    path = tmp_path/"staged.db"
    scope = sync.Scope("fixture", "A", "USD")
    sync.initialize(path, scope, 100, [("A", "1")])

    def run(read):
        return sync.advance(path, scope, lambda _: True, read, lambda: 110, 10)

    run(lambda *_: sync.Page(scope, "", "a", 101, True, (("A", "1"),), ()))

    def change_prior(*_):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE pages SET positions='[]' WHERE cursor='a'")
        return sync.Page(scope, "a", "b", 102, True, (("A", "1"),), ())

    with pytest.raises(ValueError, match="进度已变化"):
        run(change_prior)
    assert sync.status(path)["cursor"] == "a"
    before = path.read_bytes()
    with pytest.raises(ValueError, match="第 1 批"):
        run(lambda *_: pytest.fail("read before verifying history"))
    assert before == path.read_bytes()
