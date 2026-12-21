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
