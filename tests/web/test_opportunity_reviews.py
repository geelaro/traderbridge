from datetime import datetime, timedelta
import sys
from types import SimpleNamespace

from api.dependencies import get_cache
from api.schemas.briefings import SGT
from api.services import opportunity_reviews as reviews
from data.ledger_backup import backup, restore
from .test_accounts import BASE, BUDGET, READER, book, connect, preview
from .test_decisions import POOL, ready, save
from .test_sim_orders import URL as ORDERS, scenario, fill
from .test_sim_plans import plan, observation

URL = BASE + "/opportunity-reviews"


def note(item, **overrides):
    data = dict(asset_id=item["asset_id"], horizon=item["horizon"], opportunity_version=1,
                previous=0, judgment="good", reasoning="核对现金流", discipline="等待回撤",
                outcome="pending", evidence="数据待更新", cause="unclear", lesson="保留估值依据",
                proposal="提高安全边际")
    return dict(data, **overrides)


def test_no_trade_and_pending_are_independent(ready):
    c, item = ready
    assert c.get(URL, auth=READER).status_code == 403
    assert c.post(URL+"/preview", json=note(item), auth=READER).status_code == 403
    assert c.post(URL+"/preview", json=note(item), headers={"Origin":""}).status_code == 403
    for change in [dict(outcome="poor"), dict(traded=True), dict(proposal_status="approved")]:
        assert c.post(URL+"/preview", json=note(item, **change)).status_code == 422
    before = c.get(BUDGET).json()
    stale = preview(c, URL, note(item))
    save(c, URL, note(item))
    assert c.post(URL+"/confirm", json=stale).status_code == 409
    save(c, URL, note(item, previous=1, lesson="补充数据来源"))
    board = c.get(URL).json()
    assert board["week"]["ids"] == [2] and len(board["history"]) == 2
    assert board["week"]["pending"] == board["week"]["proposals"] == 1
    assert not board["week"]["traded"]
    snap = board["history"][0]["snapshot"]
    assert not snap["case"]["links"] and snap["proposal_status"] == "pending"
    assert c.get(BUDGET).json() == before


def test_week_and_maturity(ready, monkeypatch):
    c, item = ready
    today = datetime.now(SGT)
    save(c, URL, note(item))
    later = today + timedelta(days=14)
    monkeypatch.setattr(reviews, "_now", lambda: later)
    save(c, URL, note(item, previous=1, outcome="good", proposal=None))
    now = c.get(URL).json()
    assert now["week"]["pending"] == now["week"]["proposals"] == 0
    assert now["week"]["ids"] == [2]
    prior = c.get(URL, params=dict(day=today.date().isoformat())).json()
    assert prior["week"]["ids"] == [1] and prior["week"]["pending"] == 1


def test_simulated_fill_requires_new_preview_and_survives_restore(scenario, book, tmp_path, monkeypatch):
    c, item, check, order = scenario
    c.post(check, json=observation())
    save(c, ORDERS, order)
    pending = preview(c, URL, note(item))
    assert not c.get(URL).json()["cases"][0]["traded"]
    save(c, ORDERS, fill(plan_id=order["plan_id"]))
    assert c.post(URL+"/confirm", json=pending).status_code == 409
    save(c, URL, note(item))
    case = c.get(URL).json()["cases"][0]
    assert case["traded"]
    link = case["links"][0]
    assert link["decision"]["snapshot"]["reservation"]["id"] == 1
    assert link["plan"]["snapshot"]["terms"]["invalidation"] == "竞争优势消失"
    assert link["events"][-1]["snapshot"]["report"]["filled"] == 2
    save(c, POOL, dict(case["opportunity"]["item"], previous=1, thesis="修订假设"))
    save(c, URL, note(item, opportunity_version=2))
    board = c.get(URL).json()
    assert board["week"]["traded"] == 1 and len(board["week"]["ids"]) == 2
    assert not board["cases"][0]["traded"]
    assert board["history"][1]["snapshot"]["case"] == case
    vault, dest = tmp_path/"r.vault", tmp_path/"new.pios.db"
    backup(book, vault, "test-password-r08", accounts=True)
    restore(vault, dest, "test-password-r08", accounts=True)
    source = c.app.dependency_overrides[get_cache]().db_path
    assert reviews.board(dest, source)["history"] == board["history"]

    monkeypatch.setenv("TRADERBRIDGE_ACCOUNTS_DB", str(dest))
    monkeypatch.setitem(sys.modules, "pios_core", None)
    with connect() as restarted:
        restarted.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=source)
        assert restarted.get(URL).json() == board
        # The restored review is still readable if the separate research store is offline.
        restarted.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=tmp_path/"offline.db")
        historical = restarted.get(URL).json()
        assert historical["history"] == board["history"]
        assert historical["week"] == board["week"]
        assert historical["cases"] == []
        assert not (tmp_path/"offline.db").exists()


def test_research_mismatch_preserves_history_and_blocks_only_affected_edits(ready, tmp_path):
    import sqlite3
    from contextlib import closing
    from .test_decisions import URL as decisions

    c, item = ready
    save(c, URL, note(item))
    save(c, decisions, dict(item, status="defer"))
    short = dict(item, horizon="short")
    from .test_opportunities import ITEM
    save(c, POOL, dict(ITEM, horizon="short"))
    save(c, URL, note(short))
    initial = c.get(URL).json()
    assert initial["unavailable"] == 0
    edit = note(item, previous=1)
    token = preview(c, URL, edit)
    with closing(sqlite3.connect(tmp_path / "research.db")) as db, db:
        db.execute("DELETE FROM opportunities WHERE horizon='medium'")
    assert c.post(URL + "/confirm", json=token).status_code == 409
    board = c.get(URL).json()
    assert board["unavailable"] == 1 and board["history"] == initial["history"]
    assert [case["opportunity"]["item"]["horizon"] for case in board["cases"]] == ["short"]
    save(c, URL, note(short, previous=1))
    with closing(sqlite3.connect(tmp_path / "research.db")) as db, db:
        db.execute("UPDATE opportunities SET recorded_at='2000-01-01' WHERE horizon='short'")
    board = c.get(URL).json()
    assert board["unavailable"] == 2 and not board["cases"] and len(board["history"]) == 3
    assert c.post(URL + "/preview", json=note(short, previous=2)).status_code == 409


def test_review_and_notice_feeds_before_account_registration(book):
    with connect() as client:
        response = client.get(URL + "?day=2024-02-29")
        assert response.status_code == 200
        data = response.json()
        assert data["ledger_present"] is False
        assert data["cases"] == data["history"] == data["week"]["ids"] == []
        assert data["week"]["start"] == "2024-02-26"
        assert not book.exists()
        client.auth = READER
        assert client.get(URL).status_code == 403
        assert client.get(BASE + "/sim-plans/notices").status_code == 403
    assert not book.exists()


def test_initial_notice_page_does_not_mask_missing_cursor(book):
    import pytest
    pytest.importorskip("pios_core")
    with connect() as client:
        path = BASE + "/sim-plans/notices"
        response = client.get(path)
        assert response.status_code == 200
        data = response.json()
        assert data["ledger_present"] is False and not data["events"]
        assert data["through"] == data["cursor"] == 0 and not data["has_more"]
        assert client.get(path + "?after=1").status_code == 422
        assert client.get(path + "?through=1").status_code == 422
    assert not book.exists()
