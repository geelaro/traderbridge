from datetime import date, datetime, timedelta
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
