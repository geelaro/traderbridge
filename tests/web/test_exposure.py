"""Two-account, owner-only replay on immutable wealth versions."""
import pytest

from api.services import exposure, local_actions
from .test_accounts import HEADER, READER, WEALTH, add_fund, book, connect, register
from .test_decisions import save

URL = WEALTH + "/exposure"
DAY = "2025-03-01"


def seed(c):
    local_actions.WATCHLIST.write_text('[[watchlist]]\nsymbol="NVDA"\n[[watchlist]]\nsymbol="TESTA"\n')
    accounts = {}
    for symbol, qty, cash in [("NVDA", 10, 0), ("TESTA", 50, 4000)]:
        account = register(c, "测试"+symbol)
        accounts[account.split("/")[-1]] = "invest"
        add_fund(c, account, "opening", cash, "cash-"+symbol, debt="0")
        save(c, account, dict(text=HEADER+f"test-{symbol},{symbol},2025-02-03,opening,{qty},90,0\n"))
    plan = dict(day=DAY, complete=True, base="USD", scope=accounts, reserve="0",
                prices={s: dict(day=DAY, value="100", source="测试") for s in ("NVDA", "TESTA")})
    for base in ("USD", "CNY"):
        save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=dict(plan, base=base)))


def sample():
    row = dict(disclosed="2025-02-25", available="2025-02-27", revision=2,
               components=[dict(symbol="NVDA", weight_pct="8")])
    fund = dict(name="测试基金 A", identifier="TEST-A", exchange="TEST", source="测试披露",
                valid_from="2025-01-01", editions=[
                    dict(row, revision=3, available="2025-03-02", components=[]), row,
                    dict(row, revision=1, components=[]), row.copy()])
    return dict(version=1, stocks={"NVDA": dict(industry="芯片", currency="USD", region="美国",
                                                ai="算力", factors=["科技", "成长"])}, funds={"TESTA": fund})


def test_access_and_missing_extension(book, monkeypatch):
    with connect() as c:
        assert c.post(URL, json=sample(), auth=READER).status_code == 403
        assert c.post(URL, json=sample(), headers={"Origin": ""}).status_code == 403
        seed(c)
        monkeypatch.setattr(exposure, "import_module", lambda _: None)
        assert c.post(URL, json=sample()).status_code == 503
        assert c.post(URL, json=dict(sample(), stocks={})).status_code == 422


def test_disclosure_replay(book):
    pytest.importorskip("pios_core")
    with connect() as c:
        seed(c)
        data = sample()
        r = c.post(URL, json=data)
        assert r.status_code == 200, r.text
        result = r.json()
        assert result["adjustable"] == ["NVDA"]
        assert result["net"] == "10000" and result["unknown"] == "4600.000000"
        assert result["groups"]["symbol"][1]["pct"] == "14.0000"
        assert result["selected"]["TESTA"]["edition"]["revision"] == 2
        assert "no-store" in r.headers["cache-control"]
        fx = c.post(URL, json=dict(data, version=2)).json()
        assert {r["symbol"]: r["original"] for r in fx["unpriced"] if r["kind"] == "security"} == {
            "NVDA": "1000.0000000000000000", "TESTA": "5000.0000000000000000"}
        assert fx["net"] is None and len(fx["unpriced"]) == 3 and fx["issues"]
    with connect() as c:
        editions = data["funds"]["TESTA"]["editions"]
        editions.reverse()
        assert c.post(URL, json=data).json() == result
        editions[0]["components"] = []
        assert c.post(URL, json=data).status_code == 422
        editions.clear()
        missing = c.post(URL, json=data).json()
        assert missing["unknown"] == "5000.000000"
        assert missing["groups"]["symbol"][1]["total"] == "1000.000000"


def test_incomplete_marks_and_invalid_weights(book):
    pytest.importorskip("pios_core")
    with connect() as c:
        seed(c)
        plan = c.get(WEALTH, params={"version": 1}).json()["plan"]
        del plan["prices"]["NVDA"]
        save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
        data = dict(sample(), version=3)
        result = c.post(URL, json=data).json()
        assert result["net"] is None and result["unpriced"][0]["original"] is None
        assert all(r["pct"] is None for r in result["groups"]["symbol"])
        fund = data["funds"]["TESTA"]
        fund["editions"] = [fund["editions"][1]]
        components = fund["editions"][0]["components"]
        components.append(dict(symbol="INTC", weight_pct="93"))
        assert c.post(URL, json=data).status_code == 422
        components.pop()
        fund["valid_until"] = "2025-02-28"
        assert c.post(URL, json=data).status_code == 422
