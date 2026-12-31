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
        # Default path is enabled, but no account data is accessible before login.
        assert c.get(BASE).status_code == 403
    for path in ("x.pios.db", str(book.with_suffix(".sqlite")), str(book)):
        monkeypatch.setenv("TRADERBRIDGE_ACCOUNTS_DB", path)
        monkeypatch.setenv("TRADERBRIDGE_DB", str(book))
        with pytest.raises(RuntimeError):
            create_app()


def test_custom_broker_manual_positions(book):
    with connect() as c:
        body = dict(broker="OTHER", alias="长期", broker_name=" 华盛证券 (HK) ")
        for name in ("  ", "123456", "<script>", "A" * 41, "ibkr"):
            assert c.post(BASE, json=dict(body, broker_name=name)).status_code == 422
        assert c.post(BASE, json=dict(body, broker="FUTU")).status_code == 422
        assert not book.exists()
        custom = c.post(BASE, json=body).json()
        assert custom["broker"] == "华盛证券 (HK)"
        assert c.post(BASE, json=dict(broker="OTHER", alias="旧版")).json()["broker"] == "OTHER"
        for url in (BASE + "/" + custom["id"], register(c)):
            assert c.post(url + "/confirm", json=preview(c, url)).status_code == 200
    with connect() as c:
        report = c.get(BASE).json()
        account = next(a for a in report["accounts"] if a["account"] == custom["id"])
        assert account["broker"] == "华盛证券 (HK)"
        assert account["balances"][0]["quantity"] == "10"
        assert report["balances"][0]["quantity"] == "20"
        assert not c.get("/api/v1/holdings").json()["balances"]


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


def test_undo_cannot_restore_delisted_holding(book):
    with connect() as c:
        a = register(c)
        assert c.post(a + "/confirm", json=preview(c, a)).status_code == 200
        sale = dict(OPEN, kind="sell", external_id="close")
        batch = c.post(a + "/confirm", json=preview(c, a, sale)).json()
        undo = dict(batch=batch["batch"], revision=batch["revision"])
        local_actions.WATCHLIST.write_text("watchlist = []")
        assert c.post(a + "/undo", json=undo).status_code == 409
        assert c.get(BASE).json()["balances"][0]["quantity"] == "0"
        local_actions.WATCHLIST.write_text('[[watchlist]]\nsymbol="GOOGL"\n')
        assert c.post(a + "/undo", json=undo).status_code == 200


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


FUNDS = BASE + "/funds"


def movement(account, kind, amount, ref, **extra):
    return dict(account_id=account.split("/")[-1], kind=kind, amount=str(amount), external_id=ref,
                day=extra.pop("day", "2025-02-03"), currency=extra.pop("currency", "USD"), **extra)


def add_fund(c, *args, **kwargs):
    body = movement(*args, **kwargs)
    token = preview(c, FUNDS, body)
    response = c.post(FUNDS + "/confirm", json=token)
    assert response.status_code == 200, response.text
    return c.get(FUNDS).json()


def test_cash_balances_transfer_fx_check_and_restore(book, tmp_path):
    from api.services.funds import overview
    from data.ledger_backup import backup, restore

    with connect() as c:
        assert c.get(FUNDS, auth=READER).status_code == 403
        assert not c.get(FUNDS).json()["balances"] and not book.exists()
        a, b = register(c), register(c, "样本乙")
        add_fund(c, a, "opening", 500, "start", debt="10")
        add_fund(c, b, "opening", 0, "start", debt="0")
        add_fund(c, b, "opening", 0, "cn", currency="CNY", debt="0")
        add_fund(c, a, "deposit", 100, "in")
        add_fund(c, a, "withdrawal", 20, "out")
        add_fund(c, a, "borrow", 50, "loan")
        add_fund(c, a, "repay", 15, "repay")
        add_fund(c, a, "dividend", 7, "div")
        add_fund(c, a, "fee", 2, "fee")
        result = add_fund(c, a, "transfer", 200, "move", peer=b.split("/")[-1])
        assert [r["cash"] for r in result["balances"]] == ["420", "200", "0"]
        assert result["totals"][0] == dict(currency="USD", cash="620", debt="45", external="80")
        result = add_fund(c, b, "fx", 100, "fx", target_currency="CNY", received="710.50")
        assert result["history"][0]["rate"] == "7.105"
        assert result["totals"][0]["cash"] == "520"
        assert result["totals"][1]["cash"] == "710.50"
        assert result["totals"][1]["external"] == "0"
        check = add_fund(c, a, "check", 425, "statement", debt="44")
        assert check["history"][0]["cash_gap"] == "5"
        assert check["history"][0]["debt_gap"] == "-1"
        assert check["balances"] == result["balances"]
        vault, copy = tmp_path / "funds.tbvault", tmp_path / "restored.pios.db"
        backup(book, vault, "synthetic-fixture-pass", accounts=True)
        restore(vault, copy, "synthetic-fixture-pass", accounts=True)
        assert overview(copy) == check
        for kind in ("check", "fx", "transfer"):
            info = c.get(FUNDS).json()
            assert info["latest"]["kind"] == kind
            undo = dict(id=info["latest"]["id"], revision=info["revision"])
            assert c.post(FUNDS + "/undo", json=undo).status_code == 200
            assert c.post(FUNDS + "/undo", json=undo).status_code == 409
        after = c.get(FUNDS).json()
        assert [r["cash"] for r in after["balances"]] == ["620", "0", "0"]
        assert len(after["cancelled"]) == 3
        assert overview(copy) == check


def test_funds_conflicts_and_lazy_upgrade(book):
    with connect() as c:
        a, b = register(c), register(c, "样本乙")
        opening = movement(a, "opening", 100, "init", debt="5")
        token = preview(c, FUNDS, opening)
        with closing(sqlite3.connect(book)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert c.post(a + "/confirm", json=token).status_code == 409
        assert c.post(FUNDS + "/confirm", json=token).status_code == 200
        assert c.post(FUNDS + "/confirm", json=token).status_code == 409
        before = c.get(FUNDS).json()
        for body in [opening, dict(opening, external_id="different"),
                     movement(a, "fee", 5, "init"), movement(a, "repay", 6, "bad"),
                     movement(a, "transfer", 1, "bad", peer=b.split("/")[-1]),
                     movement(a, "transfer", 1, "bad", peer=a.split("/")[-1]),
                     movement(a, "fx", 10, "bad", target_currency="USD", received="1"),
                     movement(a, "withdrawal", 101, "bad"), movement(a, "deposit", 0, "bad"),
                     movement(a, "fee", 2, "bad", day="2025-02-02")]:
            assert c.post(FUNDS + "/preview", json=body).status_code == 409
        assert c.get(FUNDS).json() == before
        stale = preview(c, FUNDS, movement(a, "deposit", 1, "d"))
        assert c.post(a + "/confirm", json=preview(c, a)).status_code == 200
        assert c.post(FUNDS + "/confirm", json=stale).status_code == 409


def test_trade_cash_split_and_fee_replay(book):
    with connect() as c:
        a = register(c)
        rows = HEADER + ("buy,GOOGL,2025-02-03,buy,10,20,1\n"
                         "s,GOOGL,2025-02-04,split,2,0,0\n"
                         "sell,GOOGL,2025-02-05,sell,5,15,1\n")
        batch = c.post(a + "/confirm", json=preview(c, a, {"text": rows})).json()
        assert batch["balances"] == [dict(symbol="GOOGL", quantity="15", basis="150.75", realized="23.75")]
        assert len(c.get(FUNDS).json()["pending"]) == 2
        result = add_fund(c, a, "opening", 300, "init", debt="0")
        assert result["totals"] == [dict(currency="USD", cash="173", debt="0", external="0")]
        assert result["history"][0]["source_line"] == 4
        undo = dict(batch=batch["batch"], revision=batch["revision"])
        assert c.post(a + "/undo", json=undo).status_code == 200
        assert c.get(FUNDS).json()["totals"][0]["cash"] == "300"


def test_backdated_withdrawal_rechecks_later_cash_before_replenishment(book):
    with connect() as c:
        a = register(c)
        add_fund(c, a, "opening", 100, "start", debt="0")
        add_fund(c, a, "withdrawal", 80, "out", day="2025-02-05")
        add_fund(c, a, "deposit", 100, "in", day="2025-02-06")
        body = movement(a, "withdrawal", 50, "late", day="2025-02-04")
        rejected = c.post(FUNDS + "/preview", json=body)
        assert rejected.status_code == 409 and "2025-02-05" in rejected.json()["detail"]
        assert c.get(FUNDS).json()["totals"][0]["cash"] == "120"


def test_cash_upgrade_rolls_back_and_snapshots_do_not_double_count(book, monkeypatch):
    from data import account_ledger

    with connect() as c:
        a = register(c)
        body = movement(a, "opening", 100, "start", debt="0")
        token = preview(c, FUNDS, body)
        original = account_ledger.save_fund

        def fail_after_insert(db, row):
            original(db, row)
            raise sqlite3.OperationalError("synthetic failure")

        with monkeypatch.context() as patch:
            patch.setattr(account_ledger, "save_fund", fail_after_insert)
            assert c.post(FUNDS + "/confirm", json=token).status_code == 409
        with closing(sqlite3.connect(book)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 1
            assert not db.execute("SELECT name FROM sqlite_master WHERE name='pios_funds'").fetchone()
        assert c.post(FUNDS + "/confirm", json=token).status_code == 409
        add_fund(c, a, "opening", 100, "start", debt="0", day="2025-02-04")
        trade = dict(OPEN, kind="buy")
        assert c.post(a + "/confirm", json=preview(c, a, trade)).status_code == 200
        after = add_fund(c, a, "check", 110, "statement", debt="0", day="2025-02-06")
        assert after["totals"][0]["cash"] == "100"
        assert len(after["pending"]) == 1
        after = add_fund(c, a, "deposit", 10, "late", day="2025-02-05")
        assert after["history"][0]["cash_gap"] == "0"
        assert after["totals"][0]["external"] == "10"


def test_same_day_trade_cash_and_reverse_split(book):
    with connect() as c:
        a = register(c)
        add_fund(c, a, "opening", 0, "start", debt="0")
        assert c.post(a + "/confirm", json=preview(c, a)).status_code == 200
        split = dict(OPEN, external_id="split", kind="split", quantity="0.5", price="0")
        assert c.post(a + "/confirm", json=preview(c, a, split)).json()["balances"][0]["quantity"] == "5.0"
        sale = dict(OPEN, external_id="sale", kind="sell", quantity="1", price="120", fee="1")
        assert c.post(a + "/confirm", json=preview(c, a, sale)).status_code == 200
        state = add_fund(c, a, "withdrawal", 119, "out")
        assert state["totals"][0]["cash"] == "0"
        assert state["totals"][0]["external"] == "-119"


WEALTH = BASE + "/wealth"


def test_wealth_consolidation_versions_and_restore(book, tmp_path):
    from api.services.wealth import overview
    from data.ledger_backup import backup, restore

    with connect() as c:
        assert c.get(WEALTH, auth=READER).status_code == 403
        assert c.get(WEALTH).json()["result"]["net"] is None and not book.exists()
        a, b = register(c), register(c, "样本乙")
        add_fund(c, a, "opening", 100, "init", debt="10")
        add_fund(c, b, "opening", 1000, "init", debt="0", currency="CNY")
        assert c.post(a + "/confirm", json=preview(c, a)).status_code == 200
        day = OPEN["day"]
        plan = dict(base="CNY", day=day, complete=True, reserve="200",
                    scope={p.split("/")[-1]: "invest" for p in (a, b)},
                    prices={"GOOGL": dict(value="60", source="sample", day=day)},
                    rates={"USD": dict(value="7", source="sample", day=day)},
                    other=[dict(name="锁定", kind="locked", amount="500"),
                           dict(name="贷款", kind="debt", amount="30")],
                    goals=dict(safety=dict(target="6000", deadline="2030-01-01",
                                           contribution="600", liquidity="1600")))
        body = dict(revision=c.get(WEALTH).json()["revision"], plan=plan)
        for change in [dict(complete=False), dict(scope={}), dict(prices={}), dict(rates={}),
                       dict(day="2025-02-04"), dict(reserve="2000")]:
            r = c.post(WEALTH + "/preview", json=dict(body, plan={**plan, **change})).json()["result"]
            assert r["issues"] and r["net"] is None and r["goals"]["safety"]["gap"] is None
            assert not r["allocation"] and all(row["weight"] is None for row in r["lines"])
        token = preview(c, WEALTH, body)
        with closing(sqlite3.connect(book)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert c.post(WEALTH + "/confirm", json=token).json()["version"] == 1
        assert c.post(WEALTH + "/confirm", json=token).status_code >= 400
        first = c.get(WEALTH + "?version=1").json()
        result = first["result"]
        assert result["issues"] == []
        assert [result[k] for k in ("gross", "net", "investable", "liquidity")] == [
            "6400", "6300", "5600", "1500"]
        assert float(result["lines"][0]["weight"]) == pytest.approx(4200 / 6400)
        assert result["goals"]["safety"]["gap"] == "400"
        assert result["goals"]["safety"]["liquid_gap"] == "100"
        body.update(revision=c.get(WEALTH).json()["revision"])
        token = preview(c, WEALTH, body)
        add_fund(c, a, "deposit", 10, "later")
        assert c.post(WEALTH + "/confirm", json=token).status_code == 409
        assert c.post(WEALTH + "/preview", json=body).status_code == 409
        body.update(revision=c.get(WEALTH).json()["revision"])
        plan["scope"][b.split("/")[-1]] = "personal"
        token = preview(c, WEALTH, body)
        assert c.post(WEALTH + "/confirm", json=token).json()["version"] == 2
        assert c.get(WEALTH).json()["result"]["investable"] == "4670"
        register(c, "待补期初")
        assert c.get(WEALTH).json()["result"]["net"] is None
        vault, copy = tmp_path / "wealth.tbvault", tmp_path / "copy.pios.db"
        backup(book, vault, "synthetic-fixture-pass", accounts=True)
        restore(vault, copy, "synthetic-fixture-pass", accounts=True)
        assert overview(copy, 1) == first
        assert overview(copy) == overview(book)


BUDGET = BASE + "/budget"


def test_wealth_requires_currency_opening_and_fresh_split_marks(book):
    from api.services import wealth
    from data import account_ledger

    with connect() as c:
        a = register(c)
        add_fund(c, a, "opening", 100, "yuan", currency="CNY", debt="0")
        assert c.post(a + "/confirm", json=preview(c, a)).status_code == 200
        mark = dict(day=OPEN["day"], value="100", source="sample")
        plan = dict(base="CNY", day=OPEN["day"], complete=True, reserve="0",
                    scope={a.split("/")[-1]: "invest"}, prices={"GOOGL": mark},
                    rates={"USD": dict(mark, value="7")})

        def save():
            body = dict(revision=c.get(WEALTH).json()["revision"], plan=plan)
            assert c.post(WEALTH + "/confirm", json=preview(c, WEALTH, body)).status_code == 200
            return c.get(WEALTH).json()["result"]

        missing = save()
        assert missing["net"] is None and "USD" in str(missing["issues"])
        add_fund(c, a, "opening", 0, "usd", debt="0")
        assert save()["net"] == "7100"
        split = dict(OPEN, kind="split", external_id="split", quantity="2", price="0")
        batch = c.post(a + "/confirm", json=preview(c, a, split)).json()
        current = c.get(WEALTH).json()
        assert current["result"]["net"] is None and not current["plan"]["prices"]
        assert c.get(WEALTH + "?version=2").json()["result"]["net"] == "7100"
        with account_ledger.transaction(book) as db:
            snapshot = wealth.read_book(db)
        assert snapshot.confirmed_plan["prices"]["GOOGL"] == mark
        assert snapshot.confirmed_result["net"] == "7100"
        assert not snapshot.book["plan"]["prices"]
        mark["value"] = "50"
        assert save()["net"] == "7100"
        undo = dict(batch=batch["batch"], revision=batch["revision"])
        assert c.post(a + "/undo", json=undo).status_code == 200
        assert c.get(WEALTH).json()["result"]["net"] is None


def test_budget_merged_exposure_reservation_and_restore(book, tmp_path):
    from datetime import date
    from api.services.budget import overview
    from data.ledger_backup import backup, restore

    with connect() as c:
        assert c.get(BUDGET, auth=READER).status_code == 403
        assert not c.get(BUDGET).json()["report"]["allowed"] and not book.exists()
        a, b = register(c), register(c, "样本乙")
        for account in (a, b):
            add_fund(c, account, "opening", 500, "init", debt="0")
            assert c.post(account+"/confirm", json=preview(c, account)).status_code == 200
        day = date.today().isoformat()
        plan = dict(base="USD", day=day, complete=True, reserve="0",
                    scope={p.split("/")[-1]: "invest" for p in (a, b)},
                    prices={"GOOGL": dict(value="50", source="sample", day=day)})
        token = preview(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
        assert c.post(WEALTH+"/confirm", json=token).status_code == 200
        tags = dict(bucket="core", industry="平台", factors=["AI", "ai", "云"])
        rules = dict(targets=dict(core=55, active=35, reserve=10), basis="样本压力损失",
                     positions={"GOOGL": dict(tags, stress=10)},
                     limits=dict(single=2, portfolio=7, symbol=30, industry=70, factor=65, liquidity=10))
        proposal = dict(tags, symbol="GOOGL", amount=100, loss=30)

        def inspect(**kwargs):
            body = dict(revision=c.get(BUDGET).json()["revision"], rules=rules, checked=True)
            return c.post(BUDGET+"/preview", json={**body, **kwargs})

        def confirm_budget(data):
            return c.post(BUDGET+"/confirm", json={"token": data["token"]})

        assert inspect(rules=dict(rules, targets=dict(core=10, active=20, reserve=30))).status_code == 422
        assert inspect(rules=dict(rules, limits={})).status_code == 422
        assert not inspect(checked=False).json()["report"]["allowed"]
        assert not inspect(rules=dict(rules, positions={})).json()["report"]["allowed"]
        blocked = inspect(proposal=proposal).json()
        invalid = inspect(proposal=dict(proposal, symbol="510300")).json()
        assert "拟新增标的未列入可持仓观察列表" in invalid["report"]["issues"]
        assert confirm_budget(invalid).status_code == 409
        assert "单标的 · GOOGL 超限" in blocked["report"]["issues"]
        assert blocked["report"]["buckets"][0]["weight"] == "50"
        assert confirm_budget(blocked).status_code == 409
        with closing(sqlite3.connect(book)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        assert confirm_budget(inspect().json()).json()["version"] == 1
        assert not c.get(BUDGET).json()["report"]["allowed"]
        rules["limits"]["symbol"] = 60
        assert not inspect(proposal=dict(proposal, loss=41)).json()["report"]["allowed"]
        for key, limit, message in (("liquidity", 46, "可动用现金"), ("industry", 54, "行业")):
            custom = dict(rules, limits={**rules["limits"], key: limit})
            rejected = inspect(rules=custom, proposal=proposal).json()
            assert any(message in reason for reason in rejected["report"]["issues"])
            assert confirm_budget(rejected).status_code == 409
        ok = inspect(proposal=proposal).json()
        assert ok["report"]["allowed"]
        assert confirm_budget(ok).json()["version"] == 2
        assert confirm_budget(ok).status_code >= 400
        live = c.get(BUDGET).json()
        assert len(live["pending"]) == 1
        assert live["report"]["buckets"][2]["pending"] == "-100"
        risk = next(r for r in live["report"]["limits"] if r["name"] == "组合风险")
        assert risk["left"] == "10" and risk["pending"] == "30"
        second = inspect(proposal=dict(proposal, symbol="NEW", amount=300)).json()
        assert "组合风险 超限" in second["report"]["issues"]
        assert "因子 · AI 超限" in second["report"]["issues"]
        assert confirm_budget(second).status_code == 409
        assert confirm_budget(inspect(release=2).json()).json()["version"] == 3
        assert not c.get(BUDGET).json()["pending"]
        stale = inspect(proposal=proposal).json()
        add_fund(c, a, "deposit", 10, "after")
        assert confirm_budget(stale).status_code == 409
        assert not c.get(BUDGET).json()["report"]["allowed"]
        fresh_request = inspect(proposal=proposal).json()
        assert fresh_request["report"]["investable"] is None
        assert confirm_budget(fresh_request).status_code == 409
        assert inspect().status_code == 409
        token = preview(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
        assert c.post(WEALTH + "/confirm", json=token).status_code == 200
        assert inspect(proposal=proposal).json()["report"]["allowed"]
        vault, copy = tmp_path / "budget.tbvault", tmp_path / "copy.pios.db"
        backup(book, vault, "synthetic-fixture-pass", accounts=True)
        restore(vault, copy, "synthetic-fixture-pass", accounts=True)
        assert overview(copy, 2) == c.get(BUDGET+"?version=2").json()
        assert overview(copy) == c.get(BUDGET).json()


def test_budget_date_and_concurrent_reservations(book, monkeypatch):
    from datetime import date, timedelta
    from api.services import budget

    today = date.today()
    day = today.isoformat()
    with connect() as c:
        a = register(c)
        add_fund(c, a, "opening", 1000, "init", debt="0")
        plan = dict(base="USD", day=day, complete=True, reserve="100",
                    scope={a.split("/")[-1]: "invest"})
        body = dict(revision=c.get(WEALTH).json()["revision"], plan=plan)
        assert c.post(WEALTH+"/confirm", json=preview(c, WEALTH, body)).status_code == 200
        rules = dict(targets=dict(core=50, active=30, reserve=20), basis="样本损失假设",
                     positions={}, limits=dict(single=2, portfolio=5, symbol=50,
                                               industry=50, factor=50, liquidity=10))
        proposal = dict(symbol="GOOGL", amount=300, loss=18, industry="科技",
                        factors=["云"], bucket="active")
        payload = dict(revision=c.get(BUDGET).json()["revision"], rules=rules,
                       checked=True, proposal=proposal)
        stale = c.post(BUDGET+"/preview", json=payload).json()
        assert "新标的需填写今日原币单价与来源" in stale["report"]["issues"]
        assert c.post(BUDGET+"/confirm", json={"token": stale["token"]}).status_code == 409
        proposal.update(quote=dict(value="50", day=day, source="样本"))
        first, second = [preview(c, BUDGET, payload) for _ in range(2)]
        assert c.post(BUDGET+"/confirm", json=first).status_code == 200
        assert c.post(BUDGET+"/confirm", json=second).status_code == 409
        result = c.get(BUDGET).json()
        assert result["report"]["buckets"][2]["actual"] == "900"
        assert result["report"]["buckets"][1]["pending"] == "300"
        payload.update(revision=result["revision"], proposal=None)
        before_midnight = preview(c, BUDGET, payload)

        class Tomorrow(date):
            @classmethod
            def today(cls):
                return today + timedelta(days=1)

        monkeypatch.setattr(budget, "date", Tomorrow)
        assert c.post(BUDGET+"/confirm", json=before_midnight).status_code == 409
        current = c.get(BUDGET).json()
        assert not current["report"]["allowed"]
        assert "估值非今日，请更新价格和汇率" in current["report"]["issues"]
        assert c.get(BUDGET+"?version=1").json()["report"]["allowed"]

        monkeypatch.setattr(budget, "date", date)
        add_fund(c, a, "deposit", 50, "new-cash")
        previous = c.get(BUDGET).json()
        rules["limits"]["single"] = 100
        payload.update(revision=c.get(BUDGET).json()["revision"], release=1)
        release = preview(c, BUDGET, payload)
        assert c.post(BUDGET + "/confirm", json=release).status_code == 200
        released = c.get(BUDGET).json()
        assert not released["pending"]
        assert released["rules"] == previous["rules"]
        assert not released["checked"]


def test_cancelled_only_history_is_discoverable_without_affecting_totals(book):
    with connect() as c:
        first = register(c)
        second = register(c, "测试B")
        batch = c.post(first + "/confirm", json=preview(c, first)).json()
        undo = dict(batch=batch["batch"], revision=batch["revision"])
        assert c.post(first + "/undo", json=undo).status_code == 200
        result = c.get(BASE).json()
        assert result["balances"] == []
        assert result["accounts"][0]["cancelled_symbols"] == ["GOOGL"]
        assert "entries" not in result["accounts"][0]
        active = c.post(second + "/confirm", json=preview(c, second)).json()
        result = c.get(BASE + "?symbol=GOOGL").json()
        left, right = result["accounts"]
        assert left["balances"] == [] and left["entries"][0]["cancelled"]
        assert right["cancelled_symbols"] == []
        assert result["balances"] == active["balances"]


def test_symbol_flow_page_keeps_prior_basis(book):
    with connect() as c:
        account, other = register(c), register(c, "另一个账户")
        rows = HEADER + "start,GOOGL,2025-02-03,opening,20,30,0\n" + "".join(
            f"sell{i},GOOGL,2025-02-04,sell,1,40,1\n" for i in range(13))
        assert c.post(account+"/confirm", json=preview(c, account, {"text": rows})).is_success
        url = account+"/flows?symbol=googl"
        first = c.get(url).json()
        assert first["pages"] == 2 and len(first["entries"]) == 12
        assert first["entries"][0]["external_id"] == "sell12"
        assert first["entries"][0]["realized"] == "9"
        assert c.get(url+"&page=2").json()["entries"][-1]["external_id"] == "start"
        assert not c.get(other+"/flows?symbol=GOOGL").json()["entries"]
        assert not c.get(url+"&cancelled=true").json()["entries"]
        assert c.get(url, auth=READER).status_code == 403
        batch = c.get(BASE).json()["accounts"][0]["last_batch"]
        assert c.post(account+"/undo", json=dict(batch=batch,revision=14)).is_success
        last = c.get(url+"&cancelled=true&page=2").json()
        assert len(last["entries"]) == 2 and last["revision"] == 28
