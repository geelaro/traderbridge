from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from api.dependencies import get_cache
from api.schemas.briefings import SGT
from api.schemas.decisions import GATES
from .test_accounts import BASE, BUDGET, WEALTH, READER, add_fund, book, connect, preview, register
from .test_opportunities import ITEM, MODEL
from .test_research_evidence import FACT

URL = BASE + "/decisions"
POOL = "/api/v1/research/opportunities"
EVIDENCE = "/api/v1/research/evidence"


def save(c, url, body):
    token = preview(c, url, body)
    response = c.post(url + "/confirm", json=token)
    assert response.status_code == 200, response.text
    return response.json()


def seed(c):
    a = register(c)
    add_fund(c, a, "opening", 1000, "init", debt="0")
    day = date.today().isoformat()
    plan = dict(base="USD", day=day, complete=True, reserve="0",
                scope={a.split("/")[-1]: "invest"})
    save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
    rules = dict(targets=dict(core=55, active=35, reserve=10), basis="样本风险", positions={},
                 limits=dict(single=2, portfolio=7, symbol=30, industry=70, factor=65, liquidity=10))
    proposal = dict(bucket="core", industry="平台", factors=["AI"], symbol="GOOGL", amount=100, loss=10,
                    quote=dict(value="100", source="样本", day=day))
    save(c, BUDGET, dict(revision=c.get(BUDGET).json()["revision"], rules=rules, checked=True,
                         proposal=proposal))
    now = datetime.now(SGT).date()
    due = (now + timedelta(days=10)).isoformat()
    opportunity = dict(ITEM, as_of=now.isoformat(), due=due, estimate=MODEL)
    save(c, POOL, opportunity)
    fact = dict(FACT, review_day=due)
    refs = [save(c, EVIDENCE, dict(item=dict(fact, statement=text))) for text in ("增长", "成本")]
    return dict(asset_id=ITEM["asset_id"], horizon="medium", previous=0, opportunity_version=1,
                evidence={r["id"]: 1 for r in refs}, reservation=1, status="approved",
                expires=due, reason="样本判断", gates={k: dict(result="pass", note=k) for k in GATES})


@pytest.fixture
def ready(book, tmp_path):
    with connect() as c:
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=tmp_path / "research.db")
        yield c, seed(c)


def board(c, item):
    response = c.get(URL, params={k: item[k] for k in ("asset_id", "horizon")})
    assert response.status_code == 200, response.text
    return response.json()


def approve(c, item):
    return c.post(URL+"/confirm", json=dict(**preview(c, URL, item), approve=True))


def test_compare_latest_shared_limits_and_review_priority(ready, monkeypatch):
    from api.services import comparison

    c, item = ready
    url = URL + "/comparison"
    assert c.get(url, auth=READER).status_code == 403
    original = board(c, item)["opportunity"]["item"]
    save(c, POOL, dict(original, horizon="core"))
    save(c, POOL, dict(original, horizon="core", previous=1, estimate=None))
    save(c, POOL, dict(original, asset_id="research:amazon"))
    assert approve(c, item).status_code == 200
    result = c.get(url).json()
    first, *others = result["rows"]
    assert len(others) == 2 and first["effective"] == "approved"
    assert first["edge"]["note"] == "edge" and first["reward"]["note"] == "reward"
    assert "因子 · AI" in first["shared"]
    assert {r["name"] for r in result["limits"]} == set(first["shared"])
    assert all(Decimal(r["pending"]) == 100 for r in result["limits"])
    assert any(r["version"] == 2 and r["ratio"] is None for r in others)
    assert any(r["symbol"] == "AMZN" and not r["shared"] for r in others)
    from importlib.util import find_spec
    if find_spec("pios_core"):
        assert first["ratio"] == "2.0000"
    monkeypatch.setattr(comparison, "import_module", lambda _: SimpleNamespace(API_VERSION=0))
    assert "pios_core" in c.get(url).json()["rows"][0]["ratio_issue"]


def test_new_disclosure_blocks_confirmation_and_requires_fresh_approval(ready):
    c, item = ready
    token = dict(**preview(c, URL, item), approve=True)
    save(c, EVIDENCE, dict(item=dict(FACT, statement="新增披露")))
    assert c.post(URL+"/confirm", json=token).status_code == 409
    key = approve(c, item).json()["id"]
    save(c, EVIDENCE, dict(item=dict(FACT, asset_id="research:amazon")))
    assert board(c, item)["effective"] == "approved"
    save(c, EVIDENCE, dict(item=dict(FACT, category="consensus", statement="共识变化")))
    row = c.get(URL + "/comparison").json()["rows"][0]
    assert row["effective"] == "invalid" and row["priority"] == "先复核"
    assert "共识" in row["reason"]
    body = dict(asset_id=item["asset_id"], horizon="medium", decision_id=key,
                risk_pct="1", entry="100", exit_price="90")
    assert c.post(URL+"/size", json=body).status_code == 409
    assert approve(c, dict(item, previous=1)).status_code == 200
    ctx = board(c, item)
    assert ctx["effective"] == "approved" and len(ctx["history"]) == 2


def test_six_gates_and_explicit_approval(ready):
    c, item = ready
    assert c.get(URL, params=dict(asset_id=item["asset_id"], horizon="medium"), auth=READER).status_code == 403
    assert c.post(URL+"/preview", json=item, headers={"Origin": ""}).status_code == 403
    assert c.post(URL+"/preview", json=dict(item, gates={})).status_code == 422
    for key in GATES:
        gates = {**item["gates"], key:dict(result="missing", note="待补证")}
        assert approve(c, dict(item, gates=gates)).status_code == 409
    for change in [dict(evidence={}), dict(reservation=None), dict(expires="2020-01-01")]:
        assert approve(c, dict(item, **change)).status_code == 409
    assert c.post(URL+"/confirm", json=preview(c, URL, item)).status_code == 409
    assert not board(c, item)["history"]
    token = dict(**preview(c, URL, item), approve=True)
    assert approve(c, item).status_code == 200
    assert c.post(URL+"/confirm", json=token).status_code == 409
    state = board(c, item)
    assert state["effective"] == "approved"
    saved = state["history"][0]["snapshot"]
    assert len(saved["evidence"]) == 2 and saved["budget_version"] == saved["wealth_version"] == 1
    assert len(c.get(BUDGET).json()["pending"]) == 1
    for i, status in enumerate(["defer", "reject", "watch", "pending", "invalid"], 1):
        save(c, URL, dict(item, previous=i, status=status))
        assert board(c, item)["effective"] == status


def test_changed_evidence_blocks_confirmation_and_invalidates(ready):
    c, item = ready
    token = dict(**preview(c, URL, item), approve=True)
    assert approve(c, item).status_code == 200
    ref = next(iter(item["evidence"]))
    save(c, EVIDENCE, dict(id=ref, previous=1, item=dict(FACT, reason="修订", statement="新版")))
    assert c.post(URL+"/confirm", json=token).status_code == 409
    result = board(c, item)
    assert result["effective"] == "invalid"
    assert result["history"][0]["snapshot"]["evidence"][0]["version"] == 1
    assert c.post(URL+"/preview", json=dict(item, previous=1)).status_code == 409


def test_reservation_release_and_shared_research(ready):
    c, item = ready
    opportunity = board(c, item)["opportunity"]["item"]
    save(c, POOL, dict(opportunity, horizon="core"))
    assert approve(c, item).status_code == 200
    other = dict(item, horizon="core")
    assert approve(c, other).status_code == 409
    save(c, URL, dict(other, status="pending"))
    assert len(board(c, other)["history"][0]["snapshot"]["evidence"]) == 2
    state = c.get(BUDGET).json()
    save(c, BUDGET, dict(revision=state["revision"], rules=state["rules"], checked=True, release=1))
    assert board(c, item)["effective"] == "invalid"


def test_revised_qualitative_opportunity_cannot_pass(ready):
    c, item = ready
    token = dict(**preview(c, URL, item), approve=True)
    save(c, POOL, dict(board(c, item)["opportunity"]["item"], previous=1, estimate=None))
    assert c.post(URL+"/confirm", json=token).status_code == 409
    assert approve(c, dict(item, opportunity_version=2)).status_code == 409


def test_budget_changes_after_preview_and_stale_evidence(ready):
    c, item = ready
    token = dict(**preview(c, URL, item), approve=True)
    state = c.get(BUDGET).json()
    save(c, BUDGET, dict(revision=state["revision"], rules=state["rules"], checked=True))
    assert c.post(URL+"/confirm", json=token).status_code == 409
    ref = save(c, EVIDENCE, dict(item=dict(FACT, review_day="2026-01-06")))
    assert approve(c, dict(item, evidence={ref["id"]:1})).status_code == 409
    assert not board(c, item)["history"]


def test_latest_other_decision_releases_approval_without_losing_history(ready):
    c, item = ready
    opportunity = board(c, item)["opportunity"]["item"]
    save(c, POOL, dict(opportunity, horizon="core"))
    other = dict(item, horizon="core")
    assert approve(c, item).status_code == 200
    assert not board(c, other)["reservations"]
    save(c, URL, dict(item, previous=1, status="invalid"))
    assert approve(c, other).status_code == 200
    state = board(c, item)
    assert not state["reservations"]
    assert [r["version"] for r in state["history"]] == [2, 1]
    save(c, URL, dict(item, previous=2, status="watch"))
    assert [r["version"] for r in board(c, item)["history"]] == [3, 2, 1]


def test_comparison_reads_all_latest_decisions_once_and_respects_hidden_owners(ready, book):
    from api.services import budget, decisions
    from data import account_ledger as ledger

    c, item = ready
    opportunity = board(c, item)["opportunity"]
    assert approve(c, item).is_success
    asset = item["asset_id"]
    views = {(asset, horizon): dict(opportunity, item=dict(opportunity["item"], horizon=horizon))
             for horizon in ("short", "core")}
    now = datetime.now(SGT)
    with ledger.transaction(book) as db:
        state = budget.read_snapshot(db).state
        queries = []
        db.set_trace_callback(queries.append)
        contexts = decisions.evaluate_opportunities(db, now, views, state, [])
        assert len([sql for sql in queries if sql.startswith("SELECT")]) == 1
        assert all(not ctx["reservations"] for ctx in contexts.values())

    save(c, URL, dict(item, previous=1, status="invalid"))
    with ledger.transaction(book) as db:
        contexts = decisions.evaluate_opportunities(db, now, views, budget.read_snapshot(db).state, [])
        assert all(ctx["reservations"][0]["id"] == item["reservation"] for ctx in contexts.values())
