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
