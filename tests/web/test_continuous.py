from datetime import datetime, timedelta

import pytest

from api.schemas.briefings import SGT
from api.services import continuous
from .test_accounts import BASE, BUDGET, OPEN, WEALTH, READER, add_fund, book
from .test_decisions import URL, EVIDENCE, FACT, POOL, approve, board, ready, save
from .test_sim_orders import URL as ORDERS, fill
from .test_sim_plans import URL as PLANS, observation
from .test_studies import PROFILE, URL as STUDIES

REVIEW = URL + "/continuous"


def prepare(c, item):
    now = datetime.now(SGT)
    original = board(c, item)["opportunity"]["item"]
    save(c, POOL, dict(original, horizon="core"))
    profile = save(c, STUDIES, dict(item=dict(PROFILE, horizon="长期", allocation_horizon="core")))
    ratings = {}
    for k in continuous.DIMENSIONS:
        stamp = (now - timedelta(days=2)).isoformat()
        claim = dict(FACT, review_day=item["expires"], source=k, statement=k,
                     event_at=stamp, published_at=stamp, acquired_at=stamp, status="current")
        ref = save(c, EVIDENCE, dict(item=claim))
        ratings[k] = dict(id=ref["id"], version=1, score="0.8", basis=k)
    item = dict(item, horizon="core", evidence={r["id"]:1 for r in ratings.values()})
    approval = approve(c, item)
    assert approval.is_success, approval.text
    account = next(iter(c.get(WEALTH+"?version=1").json()["plan"]["scope"]))
    return dict(asset_id=item["asset_id"], horizon="core", decision_id=approval.json()["id"],
                strategy=profile["id"], strategy_version=1, ratings=ratings, max_age_days=30,
                observed_at=datetime.now(SGT).isoformat(), source="manual", entry="20", exit_price="18",
                maximum="10", cost="0", slippage="0", risk_pct="1", lot=1, buffer="0.5",
                invalidated=False, cycle="monthly", invalidation="loss of moat", account_id=account, frozen="0")


@pytest.fixture
def scenario(ready):
    if not hasattr(pytest.importorskip("pios_core"), "continuous_review"):
        pytest.skip("needs pios_core 0.27.0")
    c, item = ready
    return c, prepare(c, item)


def test_continuous_caps_and_buffer(scenario, book):
    c, body = scenario
    before = book.read_bytes()
    params = dict(asset_id=body["asset_id"], horizon="core")
    assert c.get(REVIEW, params=params).json()["profiles"][0]["id"] == body["strategy"]
    assert c.post(REVIEW, json=body, auth=READER).status_code == 403
    assert c.post(REVIEW, json=body, headers={"Origin":""}).status_code == 403

    def run(**changes):
        response = c.post(REVIEW, json={**body, **changes})
        assert response.status_code == 200, response.text
        return response.json()["result"]

    assert run()["quantity"] == 4 and run()["target_pct"] == "8.000000"
    assert run(maximum="90")["quantity"] == 5
    assert run(maximum="90", cost="0.1", slippage="0.1")["quantity"] == 4
    assert run(frozen="960")["quantity"] == 2
    assert run(buffer="8")["status"] == "buffer" and run(buffer="8")["quantity"] == 0
    ratings = {k: dict(r, score="1" if k=="fundamental" else "0") for k,r in body["ratings"].items()}
    assert run(ratings=ratings)["signal"] == "0.300000"
    assert book.read_bytes() == before


def test_no_signal_bypass(scenario, monkeypatch):
    c, body = scenario
    ratings = body["ratings"].copy()
    del ratings["trend"]
    assert c.post(REVIEW, json=dict(body, ratings=ratings)).status_code == 422
    ratings["trend"] = ratings["macro"]
    old = (datetime.now(SGT)-timedelta(minutes=16)).isoformat()
    for changes in [dict(ratings=ratings), dict(max_age_days=1), dict(observed_at=old),
                    dict(decision_id=99), dict(invalidated=True, buffer="100"),
                    dict(strategy_version=2), dict(horizon="medium")]:
        assert c.post(REVIEW, json={**body, **changes}).status_code == 409
    assert c.post(REVIEW, json=dict(body, exit_price="20", buffer="100")).status_code == 422
    with monkeypatch.context() as mp:
        mp.setattr(continuous, "import_module", lambda _: None)
        assert c.post(REVIEW, json=body).status_code == 503
    add_fund(c, "/api/v1/accounts/"+body["account_id"], "deposit", 10, "changed")
    assert c.post(REVIEW, json=body).status_code == 409


def test_continuous_prior_partial_cancel(scenario):
    c, body = scenario
    terms = {k:body[k] for k in ("account_id","asset_id","horizon","decision_id","risk_pct","entry","exit_price")}
    plan_id = save(c, PLANS, dict(terms, planned_quantity=3, support="19", lower="19.5",
                                  resistance="24", invalidation="失效"))["id"]
    def result():
        return c.post(REVIEW, json=body).json()["result"]
    assert result()["quantity"] == 1
    assert c.post(PLANS+f"/{plan_id}/check", json=observation()).json()["status"] == "alert"
    save(c, ORDERS, dict(kind="open", plan_id=plan_id, ref="order"))
    save(c, ORDERS, fill(plan_id=plan_id, price="20", fee="0"))
    assert result()["quantity"] == 1
    save(c, ORDERS, dict(plan_id=plan_id, kind="cancel", ref="cancel"))
    assert result()["quantity"] == 2
    assert len(c.get(BUDGET).json()["pending"]) == 1
    save(c, STUDIES, dict(id=body["strategy"], previous=1, reason="changed", item=dict(PROFILE, entry="new")))
    assert c.post(REVIEW, json=body).status_code == 409


def test_review_save_and_stale_confirmation(scenario, book):
    c, body = scenario
    before = book.read_bytes()
    first = c.post(REVIEW, json=body).json()
    second = c.post(REVIEW, json=body).json()
    saved = c.post(REVIEW+"/confirm", json=dict(token=first["token"]))
    assert saved.status_code == 200, saved.text
    duplicate = c.post(REVIEW+"/confirm", json=dict(token=second["token"]))
    assert duplicate.json() == dict(id=saved.json()["id"], duplicate=True)
    assert c.post(REVIEW+"/confirm", json=dict(token=first["token"])).status_code == 409
    options = c.get(REVIEW, params=dict(asset_id=body["asset_id"], horizon=body["horizon"])).json()
    assert len(options["reviews"]) == 1
    assert options["reviews"][0]["report"]["result"]["quantity"] == 4
    assert book.read_bytes() == before
    stale = c.post(REVIEW, json=body).json()
    save(c, STUDIES, dict(id=body["strategy"], previous=1, reason="changed", item=dict(PROFILE, entry="new")))
    assert c.post(REVIEW+"/confirm", json=dict(token=stale["token"])).status_code == 409


def test_strategy_allocation_horizon_must_match(scenario):
    c, body = scenario
    save(c, STUDIES, dict(id=body["strategy"], previous=1, reason="changed",
                          item=dict(PROFILE, allocation_horizon="medium")))
    options = c.get(REVIEW, params=dict(asset_id=body["asset_id"], horizon="core")).json()
    assert not options["profiles"]
    assert c.post(REVIEW, json=dict(body, strategy_version=2)).status_code == 409


def test_native_reduction_is_capped_by_account_shares():
    core = pytest.importorskip("pios_core")
    if not hasattr(core, "continuous_review"):
        pytest.skip("needs pios_core 0.27.0")
    result = core.continuous_review(capital="1000", risk_pct="10", amount="100", loss="10",
        entry="10", exit_price="9", cost="0", lot=1, prior=[], scores=["0"]*4,
        maximum="80", buffer="0", slippage="0", held="500", pending="0", available="100", sellable="2")
    assert result["status"] == "reduce_review" and result["quantity"] == 2


def test_held_exposure_uses_review_quote_before_limit_check(ready):
    if not hasattr(pytest.importorskip("pios_core"), "continuous_review"):
        pytest.skip("needs pios_core 0.27.0")
    c, item = ready
    plan = c.get(WEALTH).json()["plan"]
    account = next(iter(plan["scope"]))
    save(c, BASE + "/" + account, dict(OPEN, quantity="6", price="10"))
    plan["prices"]["GOOGL"] = dict(value="10", source="opening", day=plan["day"])
    save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
    state = c.get(BUDGET).json()
    rules = state["rules"]
    rules["positions"]["GOOGL"] = dict(bucket="core", industry="平台", factors=["AI"], stress=10)
    save(c, BUDGET, dict(revision=state["revision"], rules=rules, checked=True))

    body = prepare(c, item)
    result = c.post(REVIEW, json=body).json()["result"]
    assert result["status"] == "over_limit"
    assert result["existing"] == "120.000000"
    assert result["quantity"] == 0


def test_requests_read_one_valuation_each_and_confirm_on_writer(scenario, monkeypatch):
    c, body = scenario
    reads = []
    original = continuous.ledger.wealth_version

    def tracked(db, *args):
        reads.append(db)
        return original(db, *args)

    monkeypatch.setattr(continuous.ledger, "wealth_version", tracked)
    assert c.get(REVIEW, params=dict(asset_id=body["asset_id"], horizon="core")).is_success
    assert len(reads) == 1
    preview = c.post(REVIEW, json=body).json()
    assert len(reads) == 2
    transaction = continuous.ledger.transaction
    writes = []

    def tracked_transaction(path, **options):
        writes.append(options.get("write", False))
        return transaction(path, **options)

    monkeypatch.setattr(continuous.ledger, "transaction", tracked_transaction)
    response = c.post(REVIEW + "/confirm", json=dict(token=preview["token"]))
    assert response.is_success, response.text
    assert writes == [True]
    assert len(reads) == len(set(reads)) == 3
