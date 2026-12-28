"""R08B. One synthetic GOOGL case, no broker, real Rust wheel and two disposable databases."""
from contextlib import closing
from datetime import datetime, timedelta
import os
import socket
import sqlite3
from types import SimpleNamespace

import pytest

from api.dependencies import get_cache
from api.schemas.briefings import SGT
from api.schemas.decisions import GATES
from data.ledger_backup import backup, restore
from .test_accounts import BASE, BUDGET, FUNDS, HEADER, WEALTH, add_fund, book, connect, preview, register
from .test_briefings import URL as BRIEFS
from .test_decisions import EVIDENCE, POOL, URL as DECISIONS, approve, board, save
from .test_opportunities import ITEM, MODEL
from .test_opportunity_reviews import URL as REVIEWS, note
from .test_research_evidence import FACT
from .test_sim_orders import URL as ORDERS, fill
from .test_sim_plans import URL as PLANS, observation

ASSET = "research:alphabet-a"


@pytest.fixture(autouse=True)
def isolate_sdk_logs(tmp_path, monkeypatch):
    # Importing the broker guard initializes SDK logging even without a connection.
    monkeypatch.setenv("APPDATA" if os.name == "nt" else "HOME", str(tmp_path))


def _fund(c, day):
    account = register(c, "测试验收")
    key = account.split("/")[-1]
    add_fund(c, account, "opening", 900, "test-cash", debt="0")
    opening = dict(text=HEADER+"test-opening,GOOGL,2025-02-03,opening,1,90,0\n")
    batch = save(c, account, opening)
    assert batch["batch"] and batch["revision"] == 1
    duplicate = c.post(account+"/preview", json=opening).json()
    assert duplicate["errors"] and not duplicate["token"]
    funds = add_fund(c, account, "check", 900, "test-check", debt="0", day=day)
    assert funds["history"][0]["cash_gap"] == funds["history"][0]["debt_gap"] == "0"
    mark = dict(value="100", day=day, source="测试报价")
    plan = dict(base="USD", day=day, complete=True, reserve="0", scope={key:"invest"})
    revision = c.get(WEALTH).json()["revision"]
    missing = c.post(WEALTH+"/preview", json=dict(revision=revision, plan=plan)).json()
    assert missing["result"]["issues"] and missing["result"]["investable"] is None
    plan["prices"] = {"GOOGL": mark}
    save(c, WEALTH, dict(revision=revision, plan=plan))
    tags = dict(bucket="core", industry="测试平台", factors=["测试 AI"])
    rules = dict(targets=dict(core=55, active=35, reserve=10), basis="测试损失上限",
                 positions={"GOOGL":dict(tags, stress=10)},
                 limits=dict(single=2, portfolio=7, symbol=30, industry=70, factor=65, liquidity=10))
    base = dict(revision=c.get(BUDGET).json()["revision"], rules=rules, checked=True)
    proposal = dict(tags, symbol="GOOGL", amount=100, loss=10)
    rejected = preview(c, BUDGET, dict(base, proposal=dict(proposal, loss=60)))
    assert c.post(BUDGET+"/confirm", json=rejected).status_code == 409
    assert save(c, BUDGET, dict(base, proposal=proposal))["version"] == 1
    return key


def _research(c, now, due):
    day = now.date().isoformat()
    report = dict(day=day, slot="08:00", event_at=now.isoformat(), acquired_at=now.isoformat(),
                  source="测试资料", content="测试 GOOGL：收入上升，资本开支增加。")
    assert save(c, BRIEFS, report)["version"] == 1
    citation = dict(day=day, slot="08:00", version=1)
    refs = {}
    for category, statement in [("fact","测试收入上升"), ("fact","测试资本开支增加"),
                                ("judgment","测试逻辑卡：关注自由现金流")]:
        claim = dict(FACT, category=category, statement=statement, briefing=citation,
                     event_at=now.isoformat(), published_at=now.isoformat(), acquired_at=now.isoformat(),
                     bull="测试变现改善", bear="测试折旧增加", assumption="测试需求稳定",
                     invalidation="测试现金流持续下降", review_day=due)
        ref = save(c, EVIDENCE, dict(item=claim))
        refs[ref["id"]] = ref["version"]
    opportunity = dict(ITEM, as_of=day, due=due, thesis="测试搜索收入增长",
                       uncertainty="测试资本开支压力", estimate=dict(MODEL, source="测试报价"))
    bad = dict(MODEL, bull=dict(MODEL["bull"], probability_pct=31))
    assert c.post(POOL+"/preview", json=dict(opportunity, estimate=bad)).status_code == 422
    save(c, POOL, opportunity)
    save(c, POOL, dict(opportunity, horizon="short", thesis="测试未交易机会"))
    return dict(asset_id=ASSET, horizon="medium", opportunity_version=1, evidence=refs,
                reservation=1, expires=due, reason="测试风险收益可接受",
                gates={k:dict(result="pass", note="测试"+v) for k,v in GATES.items()})


def _approve(c, draft, day):
    for i, status in enumerate(("defer", "reject")):
        save(c, DECISIONS, dict(draft, status=status, previous=i))
        assert board(c, draft)["effective"] == status
    request = dict(draft, previous=2, status="approved")
    assert approve(c, dict(request, expires="2000-01-01")).status_code == 409
    assert c.post(DECISIONS+"/confirm", json=preview(c, DECISIONS, request)).status_code == 409
    result = approve(c, request)
    assert result.status_code == 200, result.text
    approved = board(c, draft)["history"][0]
    snap = approved["snapshot"]
    assert snap["actor"] == "owner" and snap["today"] == day and not snap["issues"]
    assert snap["action"] == request and snap["budget_version"] == snap["wealth_version"] == 1
    assert snap["opportunity"]["result"] == dict(weighted="113", price_pct="13.0000", net_pct="14.5000")
    assert len(snap["evidence"]) == 3
    return result.json()["id"]


def _execute(c, account, decision):
    terms = dict(account_id=account, decision_id=decision, asset_id=ASSET, horizon="medium", risk_pct="1",
                 exit_price="90", support="94", lower="95", entry="100", resistance="110",
                 invalidation="测试现金流持续下降")
    plan = save(c, PLANS, terms)
    assert plan["sizing"]["quantity"] == 1 and plan["sizing"]["risk_budget"] == "10.000000"
    check = PLANS+f"/{plan['id']}/check"
    order = dict(plan_id=plan["id"], kind="open", ref="test-order")
    assert c.post(check, json=observation("101")).json()["status"] == "waiting"
    assert c.post(ORDERS+"/preview", json=order).status_code == 409
    assert c.post(check, json=observation("100")).json()["status"] == "alert"
    save(c, ORDERS, order)
    trade = fill("test-fill", plan_id=plan["id"], quantity=1, price="100.10")
    assert not save(c, ORDERS, trade)["duplicate"]
    assert save(c, ORDERS, trade)["duplicate"]
    rows = c.get(ORDERS).json()["orders"][0]["events"]
    assert len(rows) == 2
    report = rows[-1]["snapshot"]["report"]
    assert report["spent"] == "100.220000" and report["reserved"] == "0.000000"
    assert report["over_budget"] and report["outside_band"] == ["test-fill"]
    # Later observations must not replace the alert referenced by the order.
    stale = dict(observation("100"), observed_at="2020-01-01T00:00:00Z")
    assert c.post(check, json=stale).json()["status"] == "blocked"


def exercise(c):
    now = datetime.now(SGT)
    day = now.date().isoformat()
    due = (now.date()+timedelta(days=10)).isoformat()
    account = _fund(c, day)
    draft = _research(c, now, due)
    decision = _approve(c, draft, day)
    before = [c.get(url).json() for url in (BASE, FUNDS, WEALTH, BUDGET)]
    _execute(c, account, decision)
    review = note(draft, reasoning="测试现金流假设", discipline="测试成交价超限", proposal="测试增加价格复核")
    save(c, REVIEWS, review)
    save(c, REVIEWS, dict(review, previous=1, lesson="测试保留成交偏差记录"))
    save(c, REVIEWS, dict(review, horizon="short", discipline="测试未入场", proposal=None))
    assert [c.get(url).json() for url in (BASE, FUNDS, WEALTH, BUDGET)] == before
    return day


def audit(c, day):
    result = c.get(REVIEWS).json()
    assert result["week"]["traded"] == 1 and result["week"]["pending"] == 2
    assert result["week"]["proposals"] == 1 and len(result["history"]) == 3
    untraded, latest, first = result["history"]
    assert not untraded["snapshot"]["case"]["traded"]
    assert latest["version"] == 2 and latest["snapshot"]["proposal_status"] == "pending"
    assert first["snapshot"]["case"] == latest["snapshot"]["case"]
    link = latest["snapshot"]["case"]["links"][0]
    decision = link["decision"]
    snap = decision["snapshot"]
    edition = c.get(BRIEFS+"/edition", params=dict(day=day, slot="08:00", version=1)).json()
    assert "测试 GOOGL" in edition["content"]
    for ref in snap["evidence"]:
        assert ref["briefing"] == dict(day=day, slot="08:00", version=1)
        rows = c.get(EVIDENCE, params=dict(day=day, record_id=ref["id"])).json()["rows"]
        assert rows[0]["version"] == ref["version"] and rows[0]["statement"] == ref["statement"]
    assert snap["opportunity"] == latest["snapshot"]["case"]["opportunity"]
    assert snap["reservation"] in c.get(BUDGET, params=dict(version=snap["budget_version"])).json()["pending"]
    assert c.get(WEALTH, params=dict(version=snap["wealth_version"])).json()["plan"]["base"] == "USD"
    plan = c.get(PLANS, params=dict(decision_id=decision["id"])).json()[0]
    assert plan["snapshot"] == link["plan"]["snapshot"]
    check_id = link["events"][0]["snapshot"]["check_id"]
    assert any(row["id"] == check_id and row["snapshot"]["status"] == "alert" for row in plan["checks"])
    assert c.get(ORDERS).json()["orders"][0]["events"] == link["events"]
    assert c.get(BASE+"?symbol=GOOGL").json()["accounts"][0]["last_batch"]
    from api.services.sim_orders import _replay
    replayed = _replay(plan["snapshot"], [row["snapshot"]["event"] for row in link["events"][1:]])
    assert replayed == link["events"][-1]["snapshot"]["report"]
    return result


def test_eight_steps_offline_and_restore(book, tmp_path, monkeypatch):
    pytest.importorskip("pios_core")
    attempts = []

    def offline(*args, **kwargs):
        attempts.append(True)
        pytest.fail("PIOS acceptance attempted an outbound connection")

    monkeypatch.setattr("broker.futu.FutuBroker.__init__", offline)
    monkeypatch.setattr("broker.mock.MockBroker.__init__", offline)
    research = tmp_path/"test-research.db"
    # Windows asyncio creates a loopback socketpair when TestClient starts.
    # Keep brokers blocked throughout and deny all connects during API requests.
    with connect() as c, monkeypatch.context() as network:
        network.setattr(socket.socket, "connect", offline)
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=research)
        day = exercise(c)
        baseline = audit(c, day)
        assert audit(c, day) == baseline
    vault, restored = tmp_path/"test.vault", tmp_path/"restored.pios.db"
    backup(book, vault, "test-vault-passphrase", accounts=True)
    restore(vault, restored, "test-vault-passphrase", accounts=True)
    copy = tmp_path/"research-copy.db"
    with closing(sqlite3.connect(research)) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)
    monkeypatch.setenv("TRADERBRIDGE_ACCOUNTS_DB", str(restored))
    with connect() as restarted, monkeypatch.context() as network:
        network.setattr(socket.socket, "connect", offline)
        restarted.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=copy)
        assert audit(restarted, day) == baseline
    assert not attempts


def test_restart_without_native_extension_preserves_receipts_and_orders(book, tmp_path, monkeypatch):
    """R14B: cold-start the API without the extension and again with it."""
    from .rollback_server import cold_api
    from .test_accounts import OWNER, READER, movement
    import sys
    from api.services.briefing_preview import PreviewUnavailable, preview as manual
    from data import briefings

    pytest.importorskip("pios_core")
    research = tmp_path / "research.db"
    monkeypatch.setenv("TRADERBRIDGE_DAILY_ARCHIVE", "0")

    def deny(*args, **kwargs):
        pytest.fail("Rollback attempted a broker or network connection")

    monkeypatch.setattr("broker.futu.FutuBroker.__init__", deny)
    monkeypatch.setattr("broker.mock.MockBroker.__init__", deny)

    def attach(client, network):
        network.setattr(socket.socket, "connect", deny)
        client.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=research)

    def read(client, url, **params):
        response = client.get(url, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def state(client):
        return {url: read(client, url) for url in (BASE, FUNDS, WEALTH, BUDGET, ORDERS, REVIEWS)}

    with connect() as original, monkeypatch.context() as network:
        attach(original, network)
        day = exercise(original)
        baseline = state(original)
        focus = read(original, "/api/v1/research/focus")
        deposit = movement(baseline[FUNDS]["history"][0]["account_id"], "deposit", 10, "pending-deposit", day=day)
        unconfirmed = preview(original, FUNDS, deposit)
        feed = read(original, PLANS + "/notices")
        assert [event["started"]["status"] for event in feed["events"]] == ["alert", "blocked"]
        plan = baseline[ORDERS]["orders"][0]["plan"]
        checks = read(original, PLANS, decision_id=plan["decision_id"])
        assert len(baseline[ORDERS]["orders"][0]["events"]) == 2

    ref = research, day, "08:00", 1
    pending = briefings.reserve_delivery(*ref, "pending")
    sent = briefings.reserve_delivery(*ref, "sent")
    briefings.resolve_delivery(research, sent["attempt"], "delivered", "synthetic-receipt")
    report = manual(*ref, alerts=True)
    before = book.read_bytes(), research.read_bytes()

    for missing in (True, False):
        with monkeypatch.context() as phase:
            if missing:
                phase.setitem(sys.modules, "pios_core", None)
            with cold_api(book, research, missing, OWNER) as restarted:
                assert restarted.get(BASE, auth=None).status_code == 401
                assert restarted.get(ORDERS, auth=READER).status_code == 403
                assert read(restarted, "/api/v1/research/focus") == focus
                # Use a valid local request so the token, not the origin guard, rejects the replay.
                headers = {"Origin": str(restarted.base_url).rstrip("/"), "X-TraderBridge-Action": "confirm"}
                replay = restarted.post(FUNDS + "/confirm", json=unconfirmed, headers=headers)
                assert replay.status_code == 409 and "过期" in replay.json()["detail"]
                if missing:
                    fresh = restarted.post(FUNDS + "/preview", json=deposit, headers=headers)
                    assert fresh.status_code == 200 and fresh.json()["token"]
                    unconfirmed = {"token": fresh.json()["token"]}
                assert state(restarted) == baseline
                assert read(restarted, PLANS, decision_id=plan["decision_id"]) == checks
                if missing:
                    assert restarted.get(PLANS + "/notices").status_code == 503
                    assert restarted.get(f"{PLANS}/{plan['id']}/notices").status_code == 503
                    with pytest.raises(PreviewUnavailable, match="pios_core"):
                        manual(*ref, alerts=True)
                    assert manual(*ref)["evidence"] == report["evidence"]
                else:
                    assert read(restarted, PLANS + "/notices") == feed
                    assert read(restarted, PLANS + "/notices", after=feed["cursor"])["events"] == []
                    assert manual(*ref, alerts=True)["alerts"] == report["alerts"]
                for target, attempt, expected in (("pending", pending, "unknown"), ("sent", sent, "delivered")):
                    row = briefings.delivery_status(research, target, day=day, history=True)[0]
                    assert row["status"] == expected and len(row["attempts"]) == 1
                    assert row["latest_attempt"]["attempt"] == attempt["attempt"]
            assert before == (book.read_bytes(), research.read_bytes())


def test_interrupted_upgrade_and_separate_v8_rollback(book, tmp_path, monkeypatch):
    """R14B: exercise the v10 table rebuild with populated plans, checks and events."""
    from data import account_ledger as ledger
    from data.ledger_backup import compare_accounts

    pytest.importorskip("pios_core")
    research = tmp_path / "migration-research.db"
    vault = tmp_path / "v8.tbvault"
    restored = tmp_path / "rollback.pios.db"

    def deny(*args, **kwargs):
        pytest.fail("Migration attempted a broker or outbound connection")

    monkeypatch.setattr("broker.futu.FutuBroker.__init__", deny)
    monkeypatch.setattr("broker.mock.MockBroker.__init__", deny)
    with connect() as c, monkeypatch.context() as network:
        network.setattr(socket.socket, "connect", deny)
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=research)
        day = exercise(c)
        baseline = audit(c, day)
        backup(book, vault, "test-vault-passphrase", accounts=True)
        before = book.read_bytes()

        # Interrupt after the new plan table is populated, before removing the old tables.
        denied = []

        def interrupt(action, table, column, database, trigger):
            if action == sqlite3.SQLITE_DROP_TABLE and table == "old_events":
                denied.append(table)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        with pytest.raises(sqlite3.DatabaseError):
            with ledger.transaction(book, write=True) as db:
                assert db.execute("PRAGMA user_version").fetchone()[0] == 8
                db.set_authorizer(interrupt)
                ledger.enable_journal(db)
        assert denied == ["old_events"]
        assert book.read_bytes() == before
        assert audit(c, day) == baseline

        diary = dict(kind="diary", day=day, text="迁移后记录", minutes=5, previous=0)
        save(c, BASE + "/journal", diary)
        assert audit(c, day) == baseline

    upgraded = book.read_bytes()
    restore(vault, restored, "test-vault-passphrase", accounts=True)
    from .legacy_v8 import verify_legacy_reader
    if not verify_legacy_reader(restored):
        import warnings
        warnings.warn("Pinned v8 reader unavailable in shallow checkout", stacklevel=1)
    assert compare_accounts(restored, book) == dict(
        restored_version=8, current_version=11, reordered=False,
        changes={"pios_journal": dict(added=1, missing=0, changed=0)})
    monkeypatch.setenv("TRADERBRIDGE_ACCOUNTS_DB", str(restored))
    with connect() as c, monkeypatch.context() as network:
        network.setattr(socket.socket, "connect", deny)
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=research)
        assert audit(c, day) == baseline
        assert c.get(BASE + "/journal").json()["history"] == []
    assert book.read_bytes() == upgraded


def test_verify_restored_research_links(book, tmp_path, monkeypatch, capsys):
    import json
    import sys
    from scripts import ledger_backup as cli

    pytest.importorskip("pios_core")
    source = tmp_path / "research.db"

    def deny(*args, **kwargs):
        pytest.fail("Link verification attempted a broker or outbound connection")

    monkeypatch.setattr("broker.futu.FutuBroker.__init__", deny)
    monkeypatch.setattr("broker.mock.MockBroker.__init__", deny)
    with connect() as c, monkeypatch.context() as network:
        network.setattr(socket.socket, "connect", deny)
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=source)
        exercise(c)
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["ledger_backup", "verify-links", "--accounts", str(book), str(source)])

    def verify(code):
        before = book.read_bytes(), source.read_bytes()
        if code:
            with pytest.raises(SystemExit) as exc:
                cli.main()
            assert exc.value.code == code
        else:
            cli.main()
        assert before == (book.read_bytes(), source.read_bytes())
        output = capsys.readouterr().out
        assert "GOOGL" not in output and str(book) not in output
        return json.loads(output)

    expected = {key: dict(checked=count, missing=0, mismatch=0)
                for key, count in (("opportunities", 2), ("evidence", 3), ("briefings", 1))}
    assert verify(0) == expected
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("""INSERT INTO opportunities SELECT asset_id,horizon,2,recorded_at,payload
                      FROM opportunities WHERE horizon='medium'""")
    assert verify(0) == expected
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("DELETE FROM opportunities WHERE horizon='short'")
        db.execute("UPDATE opportunities SET recorded_at='different' WHERE version=1")
        db.execute("DELETE FROM research_evidence WHERE rowid=(SELECT min(rowid) FROM research_evidence)")
        db.execute("UPDATE research_evidence SET recorded_at='different'")
        db.execute("UPDATE research_briefings SET content='changed'")
    assert verify(1) == dict(opportunities=dict(checked=2, missing=1, mismatch=1),
                             evidence=dict(checked=3, missing=1, mismatch=2),
                             briefings=dict(checked=1, missing=0, mismatch=1))
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("DROP TABLE research_briefings")
    assert verify(1)["briefings"] == dict(checked=1, missing=1, mismatch=0)
