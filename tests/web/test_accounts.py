import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.services import local_actions
from utils.env import load_toml

BASE = "/api/v1/accounts"
HOST = "http://127.0.0.1:8000"
OWNER = ("owner", "test-owner-12345")
READER = ("reader", "test-reader-12345")
HEADER = "external_id,symbol,day,kind,quantity,price,fee\n"
OPEN = dict(external_id="ref1", symbol="GOOGL", day="2025-02-03", kind="opening",
            quantity="10", price="50")


def connect():
    client = TestClient(create_app(), base_url=HOST, headers={
        "Origin": HOST, "X-TraderBridge-Action": "confirm",
    })
    client.auth = OWNER
    return client


@pytest.fixture
def book(tmp_path, monkeypatch):
    path = tmp_path / "accounts.pios.db"
    config = tmp_path / "watchlist.toml"
    config.write_text('[[watchlist]]\nsymbol="GOOGL"\n[[watchlist]]\nsymbol="510300"\n')
    monkeypatch.setattr(local_actions, "WATCHLIST", config)
    monkeypatch.setenv("TRADERBRIDGE_ACCOUNTS_DB", str(path))
    monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", OWNER[1])
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
    return path


def register(c, alias="测试A"):
    return BASE + "/" + c.post(BASE, json=dict(broker="IBKR", alias=alias)).json()["id"]


def preview(c, url, body=OPEN):
    result = c.post(url + "/preview", json=body).json()
    assert result["token"], result
    return {"token": result["token"]}


def test_access_and_isolation(book, monkeypatch):
    with connect() as c:
        assert c.get(BASE, auth=None).status_code == 401
        assert c.get(BASE, auth=READER).status_code == 403
        assert c.get("/api/v1/holdings").json()["account_books"] is True
        assert c.get("/api/v1/holdings", auth=READER).json()["account_books"] is False
        assert c.post(BASE, json={}, auth=READER).status_code == 403
        assert c.post(BASE, json={}, headers={"Origin": ""}).status_code == 403
        assert not c.get(BASE).json()["all_accounts_populated"]
        assert not book.exists()
    monkeypatch.delenv("TRADERBRIDGE_OWNER_PASSWORD")
    monkeypatch.delenv("TRADERBRIDGE_READER_PASSWORD")
    with connect() as c:
        assert c.get(BASE).status_code == 403
    monkeypatch.setenv("TRADERBRIDGE_SANDBOX", "1")
    with connect() as c:
        assert c.get(BASE).status_code == 404
    monkeypatch.delenv("TRADERBRIDGE_SANDBOX")
    monkeypatch.delenv("TRADERBRIDGE_ACCOUNTS_DB")
    with connect() as c:
        assert c.get(BASE).status_code == 404
    for path in ("x.pios.db", str(book.with_suffix(".sqlite")), str(book)):
        monkeypatch.setenv("TRADERBRIDGE_ACCOUNTS_DB", path)
        monkeypatch.setenv("TRADERBRIDGE_DB", str(book))
        with pytest.raises(RuntimeError):
            create_app()


def test_replay_two_accounts_and_restart(book):
    with connect() as c:
        a, b = register(c), register(c, "测试B")
        assert c.post(BASE, json=dict(broker="FUTU", alias="测试a")).status_code == 409
        token = preview(c, a)
        assert c.post(b + "/confirm", json=token).status_code == 409
        file = {"text": HEADER + "ref1,GOOGL,2025-02-03,opening,10,75,0\n"}
        assert c.post(b + "/confirm", json=preview(c, b, file)).status_code == 200
        first = c.post(a + "/confirm", json=token).json()
        assert c.post(a + "/confirm", json=token).status_code == 409
        sell = dict(OPEN, day="2025-02-04", kind="sell", quantity="2", price="60",
                    fee="1", external_id="ref2")
        stale = preview(c, a, sell)
        batch = c.post(a + "/confirm", json=preview(c, a, sell)).json()
        assert c.post(a + "/confirm", json=stale).status_code == 409
    with connect() as c:
        result = c.get(BASE + "?symbol=googl").json()
        assert result["all_accounts_populated"]
        assert result["assets"]["GOOGL"]["currency"] == "USD"
        assert result["balances"] == [dict(symbol="GOOGL", quantity="18", basis="1150", realized="19")]
        left, right = result["accounts"]
        assert left["balances"][0]["basis"] == "400"
        assert right["balances"][0]["basis"] == "750"
        assert right["entries"][0]["source_line"] == 2
        undo = dict(batch=left["last_batch"], revision=left["revision"])
        assert undo["batch"] == batch["batch"]
        assert left["last_import"]["size"] == 1
        assert left["last_import"]["symbols"] == ["GOOGL"]
        assert left["last_import"]["created_at"] == left["entries"][-1]["created_at"]
        assert c.post(a + "/undo", json=dict(undo, batch=first["batch"])).status_code == 409
        assert c.post(b + "/undo", json=dict(undo, revision=right["revision"])).status_code == 409
        assert c.post(a + "/undo", json=undo).json()["balances"] == first["balances"]
        assert c.post(a + "/undo", json=undo).status_code == 409
        assert c.get(BASE + "?symbol=GOOGL").json()["accounts"][0]["entries"][1]["undone_at"]
        preview(c, a, sell)


def test_validation_and_rollback(book):
    with connect() as c:
        a = register(c)
        row = "ref1,GOOGL,2025-02-03,opening,10,50,0\n"
        invalid = HEADER + row + row + row.replace("ref1,GOOGL", "ref2,510300")
        result = c.post(a + "/preview", json={"text": invalid}).json()
        assert not result["token"] and [e["line"] for e in result["errors"]] == [3, 4]
        token = preview(c, a)
        local_actions.WATCHLIST.write_text('[[watchlist]]\nsymbol="GOOGL"\n')
        assert c.post(a + "/confirm", json=token).status_code == 409
        with closing(sqlite3.connect(book)) as db:
            db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON pios_entries
                          WHEN NEW.external_id='bad' BEGIN SELECT RAISE(ABORT,'fail'); END""")
        file = {"text": HEADER + row + "bad,GOOGL,2025-02-04,buy,1,60,0\n"}
        assert c.post(a + "/confirm", json=preview(c, a, file)).status_code == 409
        assert c.get(BASE).json()["accounts"][0]["revision"] == 0
        assert c.post(a + "/confirm", json=preview(c, a)).status_code == 200
        assert not c.post(a + "/preview", json={"text": HEADER + row}).json()["token"]


def test_watchlist_cannot_remove_open_position(book):
    with connect() as c:
        a = register(c)
        assert c.post(a + "/confirm", json=preview(c, a)).status_code == 200
        config = load_toml(local_actions.WATCHLIST)
        change = dict(original="GOOGL", revision=local_actions.revision(config))
        for operation in ("delete", "edit"):
            response = c.post("/api/v1/config/watchlist",
                              json=dict(change, operation=operation, symbol="SPY"))
            assert response.status_code == 409
            assert "分户" in response.json()["detail"]
        assert load_toml(local_actions.WATCHLIST) == config


def test_foreign_file_rejected(book):
    with closing(sqlite3.connect(book)) as db:
        db.execute("CREATE TABLE unrelated(id INTEGER)")
    with connect() as c:
        assert c.post(BASE, json=dict(alias="test", broker="IBKR")).status_code == 409
    with closing(sqlite3.connect(book)) as db:
        assert db.execute("SELECT name FROM sqlite_master").fetchall() == [("unrelated",)]


def test_csv_batch_summary_matches_undo_target(book):
    with connect() as c:
        a = register(c)
        body = {"text": HEADER + "ref1,GOOGL,2025-02-03,opening,10,75,0\n"
                                "ref2,GOOGL,2025-02-04,sell,2,80,1\n"}
        handle = preview(c, a, body)
        empty = c.get(BASE).json()["accounts"][0]
        assert not empty["last_batch"] and not empty.get("last_import")
        confirmed = c.post(a + "/confirm", json=handle).json()
        item = c.get(BASE).json()["accounts"][0]
        assert item["last_batch"] == confirmed["batch"]
        assert item["last_import"]["size"] == 2
        assert item["last_import"]["symbols"] == ["GOOGL"]
        assert item["balances"] == [dict(symbol="GOOGL", quantity="8", basis="600", realized="9")]
        undo = dict(batch=item["last_batch"], revision=item["revision"])
        assert c.post(a + "/undo", json=undo).status_code == 200
        after = c.get(BASE).json()["accounts"][0]
        assert not after["balances"] and not after.get("last_import")
