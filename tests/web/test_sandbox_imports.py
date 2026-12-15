import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.main import app
from api.routes.sandbox_imports import router
from api.services import local_actions
from data.ledger_backup import backup, restore

BASE = "/api/v1/sandbox/accounts/"
RECONCILE = "/api/v1/sandbox/reconciliation"
HEADER = "external_id,symbol,day,kind,quantity,price,fee\n"
ROW = "x1,GOOGL,2025-02-03,opening,10,50,0\n"


@pytest.fixture
def client(tmp_path, monkeypatch):
    config = tmp_path / "watchlist.toml"
    config.write_text('[[watchlist]]\nsymbol="GOOGL"\n[[watchlist]]\nsymbol="510300"\n')
    monkeypatch.setattr(local_actions, "WATCHLIST", config)
    sandbox = FastAPI()
    sandbox.state.import_root = tmp_path
    sandbox.include_router(router, prefix="/api/v1")
    origin = "http://127.0.0.1:8010"
    with TestClient(sandbox, base_url=origin, headers={
        "Origin": origin, "X-TraderBridge-Action": "confirm",
    }) as http:
        yield http


def preview(client, account="A", rows=ROW):
    return client.post(BASE + account + "/preview", json={"text": HEADER + rows}).json()


def confirm(client, token, account="A"):
    return client.post(BASE + account + "/confirm", json={"token": token})


def test_sandbox_only_and_local(client):
    with TestClient(app) as normal:
        assert normal.get(BASE + "A").status_code == 404
        assert normal.get(RECONCILE).status_code == 404
    assert client.get(BASE + "C").status_code == 422
    url = BASE + "A/preview"
    assert client.post(url, json={"text": HEADER + ROW}, headers={"Origin": "https://bad.invalid"}).status_code == 403
    for invalid in ("no header", HEADER, HEADER + ROW * 501, HEADER + '"broken'):
        assert client.post(url, json={"text": invalid}).status_code == 422


def test_row_errors_block_entire_batch(client):
    invalid = [ROW, ROW.replace("x1", "x2").replace("GOOGL", "510300"),
               "x3,GOOGL,2025-02-04,sell,11,60,0", "x4,GOOGL,bad,buy,1,2,0",
               "x5,GOOGL,2025-02-04,buy,-1,3,0", "oops", ROW.replace("x1", "")]
    result = preview(client, rows=ROW + "\n".join(r.strip() for r in invalid))
    assert result["token"] is None and not result["balances"]
    assert [e["line"] for e in result["errors"]] == list(range(3, 10))
    assert client.get(BASE + "A").json() == dict(balances=[], batches=[], revision=0)


def test_two_accounts_and_conflicts(client):
    first = preview(client)
    second = preview(client)
    assert not client.get(BASE + "A").json()["balances"]
    assert confirm(client, first["token"], "B").status_code == 409
    assert confirm(client, first["token"]).is_success
    assert confirm(client, first["token"]).status_code == 409
    assert confirm(client, second["token"]).status_code == 409
    assert "重复" in preview(client)["errors"][0]["reason"]
    other = preview(client, "B", ROW.replace(",50,", ",75,"))
    assert confirm(client, other["token"], "B").is_success
    assert client.get(BASE + "A").json()["balances"][0]["basis"] == "500"
    assert client.get(BASE + "B").json()["balances"][0]["basis"] == "750"
    token = preview(client, rows="x2,GOOGL,2025-02-04,buy,1,50,2")["token"]
    local_actions.WATCHLIST.write_text('[[watchlist]]\nsymbol="KO"\n')
    assert confirm(client, token).status_code == 409


def test_reconciliation_is_read_only_and_keeps_costs_separate(client, tmp_path):
    response = client.get(RECONCILE)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    assert [a["status"] for a in response.json()["accounts"]] == ["missing", "missing"]
    assert not list(tmp_path.glob("*.db"))
    assert confirm(client, preview(client)["token"]).is_success
    partial = client.get(RECONCILE).json()
    assert partial["sandbox"] and not partial["all_accounts_populated"]
    # The same source ID in the second account must not be deduplicated.
    other = preview(client, "B", ROW.replace(",50,", ",75,"))
    assert confirm(client, other["token"], "B").is_success
    sale = preview(client, rows="x2,GOOGL,2025-02-04,sell,2,60,1")
    batch = confirm(client, sale["token"]).json()["batch"]
    summary = client.get(RECONCILE).json()
    assert summary["all_accounts_populated"]
    assert summary["balances"] == [dict(symbol="GOOGL", quantity="18", basis="1150", realized="19")]
    a, b = summary["accounts"]
    assert "entries" not in a
    assert [acc["balances"][0]["basis"] for acc in (a, b)] == ["400", "750"]
    detail = client.get(RECONCILE, params={"symbol": "googl"}).json()
    row = detail["accounts"][0]["entries"][1]
    assert (row["external_id"], row["batch"], row["source_line"], row["realized"]) == ("x2", batch, 2, "19")
    assert client.post(BASE + "A/undo", json=dict(batch=batch, revision=a["revision"])).is_success
    result = client.get(RECONCILE, params={"symbol": "GOOGL"}).json()
    assert result["balances"] == [dict(symbol="GOOGL", quantity="20", basis="1250", realized="0")]
    assert result["accounts"][0]["entries"][1]["undone_at"]
    assert result["accounts"][1] == detail["accounts"][1]


def test_reconciliation_rejects_broken_source_links(client, tmp_path):
    from data import holdings

    assert confirm(client, preview(client)["token"]).is_success
    with holdings.ledger(tmp_path / "sample-A.db", writing=True) as db:
        db.execute("UPDATE manual_imports SET undone_at=CURRENT_TIMESTAMP")
    assert client.get(RECONCILE).status_code == 409


def test_restore_preserves_batch_history_and_undo(client, tmp_path):
    first = confirm(client, preview(client)["token"]).json()["batch"]
    sale = "x2,GOOGL,2025-02-04,sell,2,60,1\nx3,GOOGL,2025-02-05,buy,2,40,1"
    check = preview(client, rows=sale)
    assert check["balances"] == [dict(symbol="GOOGL", quantity="10", basis="481", realized="19")]
    last = confirm(client, check["token"]).json()["batch"]
    before = client.get(BASE + "A").json()
    assert before["balances"] == check["balances"]
    assert client.post(BASE + "A/undo", json=dict(batch=first, revision=3)).status_code == 409
    assert client.post(BASE + "A/undo", json=dict(batch=last, revision=2)).status_code == 409
    vault = tmp_path / "sample.tbvault"
    backup(tmp_path / "sample-A.db", vault, "synthetic-passphrase")
    restore(vault, tmp_path / "sample-B.db", "synthetic-passphrase")
    assert client.get(BASE + "B").json() == before
    assert preview(client, "B", sale)["token"] is None
    assert client.post(BASE + "B/undo", json=dict(batch=last, revision=3)).is_success
    after = client.get(BASE + "B").json()
    assert after["batches"][0]["undone_at"] and after["revision"] == 5
    assert after["balances"][0]["basis"] == "500"
    assert preview(client, "B", sale)["token"]
    assert client.get(BASE + "A").json() == before


def test_mid_batch_failure_rolls_back_rows_and_metadata(client, tmp_path):
    import sqlite3
    from data import holdings

    token = preview(client, rows=ROW + "x2,GOOGL,2025-02-04,buy,1,60,0")["token"]
    with holdings.ledger(tmp_path / "sample-A.db") as db:
        db.execute("""CREATE TRIGGER reject_second BEFORE INSERT ON manual_imports
                      WHEN NEW.external_id='x2' BEGIN SELECT RAISE(ABORT, 'sample failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="sample failure"):
        confirm(client, token)
    assert client.get(BASE + "A").json() == dict(balances=[], batches=[], revision=0)


def test_import_cannot_be_partially_undone(client, tmp_path):
    from api.schemas.holdings import Undo
    from data import holdings

    assert confirm(client, preview(client)["token"]).is_success
    with holdings.ledger(tmp_path / "sample-A.db", writing=True) as db:
        with pytest.raises(holdings.LedgerConflict, match="整批"):
            holdings.record(db, Undo(symbol="GOOGL", entry_id=1, revision=1, kind="undo"))
    assert client.get(BASE + "A").json()["revision"] == 1
