from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import datetime, timedelta
import json

import pytest

from api.schemas.briefings import SGT
from api.services import sim_orders
from data import account_ledger as ledger
from data.ledger_backup import backup, restore
from .test_accounts import BASE, BUDGET, READER, book, preview, register, connect
from .test_decisions import ready, save, EVIDENCE, FACT
from .test_sim_plans import URL as PLANS, observation, plan

URL = BASE + "/sim-orders"


def fill(ref="f1", **changes):
    return dict(dict(kind="fill", ref=ref, quantity=2, price="20.01", fee="0.12",
                     executed_at=datetime.now(SGT).isoformat()), **changes)


def test_unmatched_and_permissions(book):
    with connect() as c:
        account = register(c).split("/")[-1]
        item = fill(kind="unmatched", account_id=account, symbol="GOOGL")
        assert c.get(URL, auth=READER).status_code == 403
        assert c.post(URL+"/preview", json=item, auth=READER).status_code == 403
        assert c.post(URL+"/preview", json=item, headers={"Origin": ""}).status_code == 403
        for changes in (dict(price="0"), dict(quantity=True), dict(fee="-1"), dict(plan_id=1),
                        dict(executed_at=(datetime.now(SGT)+timedelta(hours=1)).isoformat())):
            assert c.post(URL+"/preview", json=dict(item, **changes)).status_code == 422
        assert c.post(URL+"/preview", json=dict(item, symbol="UNKNOWN")).status_code == 409
        assert not save(c, URL, item)["duplicate"]
        assert save(c, URL, dict(item, price="20.010"))["duplicate"]
        assert c.post(URL+"/preview", json=dict(item, quantity=1)).status_code == 409
        result = c.get(URL).json()
        assert len(result["unmatched"]) == 1 and not result["orders"]


@pytest.fixture
def scenario(plan):
    pytest.importorskip("pios_core")
    c, item, body = plan
    key = save(c, PLANS, body)["id"]
    check = PLANS + f"/{key}/check"
    order = dict(kind="open", plan_id=key, ref="o1")
    return c, item, check, order


def test_stale_alert_and_approval(scenario):
    c, item, check, order = scenario
    assert c.post(URL+"/preview", json=order).status_code == 409
    assert c.post(check, json=observation()).json()["status"] == "alert"
    token = preview(c, URL, order)
    c.post(check, json=observation("21"))
    assert c.post(URL+"/confirm", json=token).status_code == 409
    c.post(check, json=observation())
    token = preview(c, URL, order)
    save(c, EVIDENCE, dict(id=next(iter(item["evidence"])), previous=1,
                           item=dict(FACT, reason="修订", statement="新证据")))
    assert c.post(URL+"/confirm", json=token).status_code == 409
    assert not c.get(URL).json()["orders"]


def test_partial_cancel_recovery_and_version_conflict(scenario, book, tmp_path, monkeypatch):
    c, item, check, order = scenario
    before = c.get(BASE).json(), c.get(BUDGET).json()
    c.post(check, json=observation())
    key = order["plan_id"]
    with monkeypatch.context() as patch:
        patch.setattr(sim_orders, "import_module", lambda _: None)
        assert c.post(URL+"/preview", json=order).status_code == 503
    save(c, URL, order)
    assert c.get(PLANS, params=dict(decision_id=1)).json()[0]["order_ref"] == "o1"
    assert c.post(URL+"/preview", json=dict(order, ref="o2")).status_code == 409
    cancel = dict(plan_id=key, kind="cancel", ref="c1")
    stale = preview(c, URL, cancel)
    trade = fill(plan_id=key)
    concurrent = preview(c, URL, trade)
    saved = save(c, URL, trade)
    assert c.post(URL+"/confirm", json=concurrent).json() == dict(id=saved["id"], duplicate=True)
    assert c.post(URL+"/confirm", json=stale).status_code == 409
    assert c.post(URL+"/preview", json=fill("more", plan_id=key, quantity=4)).status_code == 422
    save(c, URL, cancel)
    assert c.post(URL+"/preview", json=fill("late", plan_id=key)).status_code == 422
    data = c.get(URL).json()
    events = data["orders"][0]["events"]
    report = events[-1]["snapshot"]["report"]
    assert len(events) == 3 and report["status"] == "cancelled"
    assert report["released"] == "60.000000" and report["spent"] == "40.140000"
    assert report["outside_band"] == ["f1"] and report["over_budget"]
    assert before == (c.get(BASE).json(), c.get(BUDGET).json())
    vault, restored = tmp_path/"events.vault", tmp_path/"restored.pios.db"
    backup(book, vault, "test-password-123", accounts=True)
    restore(vault, restored, "test-password-123", accounts=True)
    assert sim_orders.overview(restored) == data

    with ledger.transaction(restored, write=True) as db:
        snap = dict(events[-1]["snapshot"], check_id=999)
        db.execute("UPDATE pios_sim_events SET snapshot=? WHERE id=?", (json.dumps(snap), events[-1]["id"]))
    with pytest.raises(ValueError, match="报价提醒"):
        backup(restored, tmp_path/"invalid.vault", "test-password-123", accounts=True)


def test_full_fill_and_cross_plan_reference_conflict(scenario):
    c, _, check, order = scenario
    c.post(check, json=observation())
    save(c, URL, order)
    key = order["plan_id"]
    data = c.get(URL).json()
    account = data["orders"][0]["plan"]["account_id"]
    orphan = fill(kind="unmatched", account_id=account, symbol="GOOGL")
    save(c, URL, orphan)
    assert c.post(URL+"/preview", json=fill(plan_id=key)).status_code == 409
    save(c, URL, fill("complete", plan_id=key, quantity=5, price="19.75"))
    last = c.get(URL).json()["orders"][0]["events"][-1]["snapshot"]["report"]
    assert last["status"] == "filled" and last["reserved"] == "0.000000"
    assert last["spent"] == "98.870000" and not last["over_budget"]
    cancel = dict(plan_id=key, kind="cancel", ref="c1")
    assert c.post(URL+"/preview", json=cancel).status_code == 422


def test_split_shared_budget_and_review(plan, book, tmp_path):
    pytest.importorskip("pios_core")
    c, _, terms = plan
    first = dict(terms, planned_quantity=2)
    tokens = [preview(c, PLANS, first) for _ in range(2)]
    barrier = Barrier(2)

    def confirm(token):
        barrier.wait(timeout=5)
        return c.post(PLANS+"/confirm", json=token)

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = sorted(pool.map(confirm, tokens), key=lambda response: response.status_code)
    assert [r.status_code for r in replies] == [200, 409]
    key = replies[0].json()["id"]
    for body in (dict(first, planned_quantity=4), dict(first, lot=3)):
        assert c.post(PLANS+"/preview", json=body).status_code == 422
    assert c.post(PLANS+"/preview", json=dict(first, risk_pct="2")).status_code == 409
    second = save(c, PLANS, dict(terms, planned_quantity=3))["id"]
    check = PLANS + f"/{key}/check"
    assert "价格止损" in c.post(check, json=observation("18")).json()["reason"]
    assert c.post(check, json=observation()).json()["status"] == "alert"
    save(c, URL, dict(kind="open", plan_id=key, ref="open"))
    save(c, URL, fill(plan_id=key, quantity=1, price="20", fee="0"))
    sale = fill("sale", plan_id=key, kind="reduce", quantity=1, reason="price_stop")
    assert c.post(URL+"/preview", json=sale).status_code == 409
    save(c, URL, dict(kind="cancel", plan_id=key, ref="cancel"))
    third = save(c, PLANS, dict(terms, planned_quantity=1))["id"]
    assert not save(c, URL, sale)["duplicate"]
    assert save(c, URL, sale)["duplicate"]
    assert c.post(URL+"/preview", json=dict(sale, ref="repeat")).status_code == 422
    assert c.post(PLANS+"/preview", json=dict(terms, planned_quantity=1)).status_code == 422
    links = c.get(BASE+"/opportunity-reviews").json()["cases"][0]["links"]
    assert {link["plan"]["id"] for link in links} == {key, second, third}
    vault, restored = tmp_path/"split.vault", tmp_path/"split.pios.db"
    backup(book, vault, "test-password-123", accounts=True)
    restore(vault, restored, "test-password-123", accounts=True)
    assert sim_orders.overview(restored) == c.get(URL).json()


def test_upgrade_legacy_and_sell_in_parts(scenario, book):
    c, _, check, order = scenario
    key = order["plan_id"]
    c.post(check, json=observation())
    save(c, URL, order)
    save(c, URL, fill(plan_id=key, quantity=5))
    sale = fill("sell1", plan_id=key, kind="reduce", reason="rebalance")
    token = preview(c, URL, sale)
    with ledger.transaction(book) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 7
        before = ledger.sim_events(db)
    assert c.post(URL+"/confirm", json=token).status_code == 200
    save(c, URL, fill("sell2", plan_id=key, kind="reduce", reason="invalidation", quantity=3))
    with ledger.transaction(book) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 10
        events = ledger.sim_events(db)
        assert events[:2] == before
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    delta = events[-1]["snapshot"]["execution"]
    assert delta["held"] == delta["quantity_gap"] == 0
    assert delta["price_delta"] == "0.050000" and delta["fee_delta"] == "0.360000"
    assert delta["elapsed_seconds"] >= 0
    assert "基本面证伪" in c.post(check, json=observation()).json()["reason"]


def test_expired_quote_blocks_confirmation_after_interruption(scenario, monkeypatch):
    c, _, check, order = scenario
    assert c.post(check, json=observation()).json()["status"] == "alert"
    token = preview(c, URL, order)

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=16)

    with monkeypatch.context() as patch:
        patch.setattr(sim_orders, "datetime", Later)
        blocked = c.post(URL+"/confirm", json=token)
        assert blocked.status_code == 409 and "报价已过期" in blocked.json()["detail"]
        assert c.post(URL+"/preview", json=order).status_code == 409
    assert not c.get(URL).json()["orders"]
    assert c.post(check, json=observation()).json()["status"] == "alert"
    save(c, URL, order)
    assert len(c.get(URL).json()["orders"]) == 1
