import sys

import pytest

from api.services import stress
from data import account_ledger as ledger
from data.ledger_backup import backup, restore
from .test_accounts import READER, WEALTH, book, connect
from .test_exposure import seed, sample

URL = WEALTH + "/stress"


def scenario():
    return dict(exposure=sample(), symbol="NVDA", target="10", manual="800",
                stock="30", market="10", rates="5", tech="20", liquidity="2",
                rates_factor="利率敏感", tech_factor="科技")


def test_access_and_incomplete_valuation(book, monkeypatch):
    with connect() as c:
        seed(c)
        data = scenario()
        assert c.get(URL+"?version=1", auth=READER).status_code == 403
        assert c.post(URL+"/preview", json=data, auth=READER).status_code == 403
        assert c.post(URL+"/preview", json=data, headers={"Origin": ""}).status_code == 403
        data["exposure"]["version"] = 2
        assert c.post(URL+"/preview", json=data).status_code == 409
        data["exposure"]["version"] = 1
        monkeypatch.setattr(stress, "import_module", lambda _: None)
        assert c.post(URL+"/preview", json=data).status_code == 503


def test_approval_and_restore(book, tmp_path, monkeypatch):
    pytest.importorskip("pios_core")
    with connect() as c:
        seed(c)
        before = c.get(WEALTH).json()
        data = scenario()
        for update in (dict(symbol="TESTA"), dict(manual="5001"), dict(stock="101")):
            assert c.post(URL+"/preview", json=data | update).status_code == 422
        response = c.post(URL+"/preview", json=data)
        assert response.status_code == 200, response.text
        result = response.json()
        again = c.post(URL+"/preview", json=data).json()
        assert result["snapshot"] == again["snapshot"]
        rows = result["snapshot"]["comparison"]
        assert rows[0]["losses"]["stock"]["pct"] == "4.2000"
        assert rows[1]["cash"] == "4400.000000"
        assert rows[2]["losses"]["tech"]["loss"] == "240.000000"
        assert c.get(URL+"?version=1").json() == []
        with ledger.transaction(book) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        body = dict(token=result["token"], decision="approved", reason="测试降低偏离")
        assert c.post(URL+"/confirm", json=dict(body, reason=" ")).status_code == 422
        assert c.post(URL+"/confirm", json=body, auth=READER).status_code == 403
        assert c.post(URL+"/confirm", json=body).status_code == 200
        for token in (body["token"], again["token"]):
            assert c.post(URL+"/confirm", json=dict(body, token=token)).status_code == 409
        third = c.post(URL+"/preview", json=dict(data, manual=None)).json()
        assert c.post(URL+"/confirm", json=dict(body, token=third["token"], decision="declined")).status_code == 200
        history = c.get(URL+"?version=1").json()
        assert [s["snapshot"]["decision"] for s in history] == ["declined", "approved"]
        assert history[1]["snapshot"]["inputs"]["manual"] == "800"
        assert c.get(WEALTH).json() == before
        with ledger.transaction(book) as db:
            assert not ledger.sim_events(db) and not ledger.sim_plans(db)
    dest, vault = tmp_path/"restored.pios.db", tmp_path/"backup.vault"
    backup(book, vault, "test-password-r09", accounts=True)
    restore(vault, dest, "test-password-r09", accounts=True)
    monkeypatch.setenv("TRADERBRIDGE_ACCOUNTS_DB", str(dest))
    monkeypatch.setitem(sys.modules, "pios_core", None)
    with connect() as c:
        assert c.get(URL+"?version=1").json() == history
