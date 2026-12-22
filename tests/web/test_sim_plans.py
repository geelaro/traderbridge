from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from api.schemas.briefings import SGT
from api.services import sim_plans
from data import account_ledger as ledger
from .test_accounts import BASE, BUDGET, READER, book, preview
from .test_decisions import EVIDENCE, FACT, approve, ready, save
from .test_position_size import request

URL = BASE + "/sim-plans"


@pytest.fixture
def plan(ready, book):
    c, item = ready
    key = approve(c, item).json()["id"]
    with ledger.transaction(book) as db:
        account = ledger.accounts(db)[0]["id"]
    return c, item, dict(request(item, key), account_id=account, support="19", lower="19.5",
                         resistance="24", invalidation="竞争优势消失")


def observation(price="20", minutes=0):
    return dict(price=price, source="手工测试",
                observed_at=(datetime.now(SGT) - timedelta(minutes=minutes)).isoformat())


def test_access_and_incompatible_extension(plan, monkeypatch):
    c, item, body = plan
    assert c.post(URL+"/preview", json=body, auth=READER).status_code == 403
    assert c.get(URL, params=dict(decision_id=body["decision_id"]), auth=READER).status_code == 403
    assert c.post(URL+"/preview", json=body, headers={"Origin": ""}).status_code == 403
    assert c.post(URL+"/preview", json=dict(body, quantity=99)).status_code == 422
    assert c.post(URL+"/preview", json=dict(body, account_id="0"*32)).status_code == 409
    monkeypatch.setattr(sim_plans, "import_module", lambda _: SimpleNamespace(API_VERSION=1))
    assert c.post(URL+"/preview", json=body).status_code == 503


def test_confirmation_rechecks_evidence(plan, book):
    pytest.importorskip("pios_core")
    c, item, body = plan
    token = preview(c, URL, body)
    save(c, EVIDENCE, dict(id=next(iter(item["evidence"])), previous=1,
                           item=dict(FACT, reason="修订", statement="新证据")))
    assert c.post(URL+"/confirm", json=token).status_code == 409
    with ledger.transaction(book) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 5


def test_alerts_are_audited_without_trades(plan, monkeypatch):
    pytest.importorskip("pios_core")
    c, item, body = plan
    assert c.post(URL+"/preview", json=dict(body, support="18")).status_code == 422
    before = c.get(BASE).json(), c.get(BUDGET).json()
    token = preview(c, URL, body)
    duplicate = preview(c, URL, body)
    saved = c.post(URL+"/confirm", json=token).json()
    assert saved["simulation_only"] and saved["sizing"]["quantity"] == 5
    assert c.post(URL+"/confirm", json=token).status_code == 409
    assert c.post(URL+"/confirm", json=duplicate).status_code == 409
    check = URL + "/" + str(saved["id"]) + "/check"
    assert c.post(check, json=observation(), auth=READER).status_code == 403
    assert c.post(check, json=observation("21")).json()["status"] == "waiting"
    assert c.post(check, json=observation("19.5")).json()["status"] == "alert"
    for minutes in (16, -1):
        assert c.post(check, json=observation(minutes=minutes)).json()["status"] == "blocked"
    with monkeypatch.context() as patch:
        patch.setattr(sim_plans, "import_module", lambda _: None)
        assert c.post(check, json=observation()).json()["code"] == 503
    assert before == (c.get(BASE).json(), c.get(BUDGET).json())
    save(c, BUDGET, dict(revision=before[1]["revision"], rules=before[1]["rules"], checked=True, release=1))
    assert c.post(check, json=observation()).json()["status"] == "blocked"
    history = c.get(URL, params=dict(decision_id=body["decision_id"])).json()
    assert len(history) == 1
    assert [e["snapshot"]["status"] for e in history[0]["checks"]] == ["blocked"]*4 + ["alert", "waiting"]


def test_archived_notices_are_owner_only_and_incremental(plan, book, monkeypatch):
    pytest.importorskip("pios_core")
    c, _, body = plan
    saved = c.post(URL+"/confirm", json=preview(c, URL, body)).json()
    base = f"{URL}/{saved['id']}"
    notices = base + "/notices"
    assert c.get(notices, auth=READER).status_code == 403
    assert c.get(notices).json()["cursor"] == 0
    assert c.get(URL+"/9999/notices").status_code == 404
    ids = []
    for price, minutes in [("20", 0), ("19.5", 0), ("21", 0), ("20", 0),
                           ("20", 16), ("20", 16), ("17", 0)]:
        result = c.post(base+"/check", json=observation(price, minutes))
        assert result.status_code == 200
        ids.append(result.json()["id"])
    before = book.read_bytes()
    response = c.get(notices)
    assert "no-store" in response.headers["Cache-Control"]
    report = response.json()
    assert report["simulation_only"] and report["historical"] and report["cursor"] == ids[-1]
    assert [(r["status"], r["count"]) for r in report["started"]] == [
        ("alert", 2), ("alert", 1), ("blocked", 2), ("blocked", 1)]
    assert "止损" in report["started"][-1]["reason"]
    assert [r["ended_at_id"] for r in report["ended"]] == [ids[2], ids[4], ids[6]]
    assert "手工测试" not in response.text and body["account_id"] not in response.text
    early = c.get(notices, params=dict(through=ids[1])).json()
    assert early["started"] == report["started"][:1] and not early["ended"]
    incremental = c.get(notices, params=dict(after=early["cursor"])).json()
    assert incremental["started"] == report["started"][1:] and incremental["ended"] == report["ended"]
    repeat = c.get(notices, params=dict(after=report["cursor"])).json()
    assert not repeat["started"] and not repeat["ended"]
    for params in [dict(after=ids[-1]+1), dict(after=ids[2], through=ids[0]), dict(through=ids[-1]+1)]:
        assert c.get(notices, params=params).status_code == 422
    monkeypatch.setattr(sim_plans, "import_module", lambda _: SimpleNamespace(API_VERSION=1))
    assert c.get(notices).status_code == 503
    assert c.get(URL, params=dict(decision_id=body["decision_id"])).status_code == 200
    assert before == book.read_bytes()


def test_bad_notice_data_does_not_change_earlier_history(plan, book):
    pytest.importorskip("pios_core")
    c, _, body = plan
    saved = c.post(URL+"/confirm", json=preview(c, URL, body)).json()
    base = f"{URL}/{saved['id']}"
    check = c.post(base+"/check", json=observation()).json()
    with ledger.transaction(book, write=True) as db:
        ledger.save_sim_check(db, saved["id"], {"simulation_only": False}, check["recorded_at"])
    assert c.get(base+"/notices").status_code == 409
    assert c.get(base+"/notices", params=dict(through=check["id"])).status_code == 200


def test_notice_feed_matches_full_replay_across_page_boundaries(plan, book, monkeypatch):
    pytest.importorskip("pios_core")
    c, _, body = plan
    first = c.post(URL+"/confirm", json=preview(c, URL, body)).json()["id"]
    feed = URL + "/notices"
    assert c.get(feed, auth=READER).status_code == 403
    assert c.get(feed).json()["through"] == 0
    stamp = datetime.now(SGT).isoformat()

    def add(db, key, status, reason):
        data = dict(simulation_only=True, status=status, reason=reason, observation=observation())
        if status == "blocked":
            data["code"] = 409
        return ledger.save_sim_check(db, key, data, stamp)

    with ledger.transaction(book, write=True) as db:
        # A second batch for the same decision must keep its own alert state.
        snapshot = ledger.sim_plans(db, first)[0]["snapshot"]
        snapshot["terms"]["planned_quantity"] = 1
        second = ledger.save_sim_plan(db, snapshot, stamp)
        a = add(db, first, "alert", "hit")
        b = add(db, second, "alert", "hit")
        repeated = add(db, first, "alert", "hit")
        stop = add(db, second, "blocked", "stop")
        waiting = add(db, first, "waiting", "outside")
        add(db, second, "blocked", "stop")
        again = add(db, first, "alert", "hit")

    response = c.get(feed)
    assert response.status_code == 200 and "no-store" in response.headers["Cache-Control"]
    assert body["account_id"] not in response.text and "手工测试" not in response.text
    entire = response.json()
    assert entire["cursor"] == entire["through"] == again and not entire["has_more"]
    assert [(r["check_id"], r["plan_id"]) for r in entire["events"]] == [
        (a, first), (b, second), (stop, second), (waiting, first), (again, first)]
    change, end = entire["events"][2:4]
    assert change["ended"]["check_id"] == b and change["started"]["status"] == "blocked"
    assert end["ended"]["check_id"] == repeated and "started" not in end

    with ledger.transaction(book, write=True) as db:
        later = add(db, second, "waiting", "outside")
    before = book.read_bytes()
    for size in (1, 2, 3, 5, 500):
        cursor, events = 0, []
        while cursor < again:
            page = c.get(feed, params=dict(after=cursor, through=again, limit=size)).json()
            assert cursor < page["cursor"] <= again and page["has_more"] == (page["cursor"] < again)
            cursor = page["cursor"]
            events.extend(page["events"])
        assert events == entire["events"]
    assert c.get(feed, params=dict(after=again)).json()["events"][0]["check_id"] == later
    assert not c.get(feed, params=dict(after=later)).json()["events"]
    for invalid in [dict(after=again, through=a), dict(through=later+1), dict(limit=0), dict(limit=501)]:
        assert c.get(feed, params=invalid).status_code == 422
    monkeypatch.setattr(sim_plans, "import_module", lambda _: None)
    assert c.get(feed).status_code == 503
    assert book.read_bytes() == before
