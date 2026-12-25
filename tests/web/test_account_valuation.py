from datetime import date, timedelta

import pandas as pd
import pytest

from api.dependencies import get_config, get_provider
from api.services import local_actions
from utils.env import load_toml
from .test_accounts import BASE, HEADER, READER, book, connect, preview, register

URL = BASE + "/valuation"


@pytest.fixture
def portfolio(book):
    pytest.importorskip("pios_core")
    with local_actions.WATCHLIST.open("a") as config:
        config.write('[[watchlist]]\nsymbol="600519"\n')
    calls = []

    class Provider:
        def get_daily(self, symbol, start, end):
            calls.append(symbol)
            if symbol == "600519":
                return pd.DataFrame()
            return pd.DataFrame({"Close": [110.]}, index=pd.to_datetime([end]))

    with connect() as client:
        client.app.dependency_overrides[get_config] = lambda: load_toml(local_actions.WATCHLIST)
        client.app.dependency_overrides[get_provider] = Provider
        yield client, calls


def add(c, alias, trades):
    account = register(c, alias)
    rows = "".join(f"ref{i},{row}\n" for i, row in enumerate(trades))
    token = preview(c, account, {"text": HEADER + rows})
    assert c.post(account+"/confirm", json=token).is_success
    return account


def test_isolation_closed_cycles_and_quote_reuse(portfolio):
    c, calls = portfolio
    assert c.get(URL, auth=READER).status_code == 403
    assert not c.get(URL).json()["currencies"]
    add(c, "甲", ["GOOGL,2025-02-03,buy,10,100,2", "GOOGL,2025-02-04,sell,5,104,1"])
    add(c, "乙", ["GOOGL,2025-02-03,opening,1,120,0", "600519,2025-02-03,buy,10,3,1"])
    add(c, "丙", ["GOOGL,2025-02-03,buy,10,100,2", "GOOGL,2025-02-04,sell,10,90,3"])
    response = c.get(URL)
    assert response.is_success and "no-store" in response.headers["cache-control"]
    data = response.json()
    assert sorted(calls) == ["600519", "GOOGL"]
    assert data["missing"] == ["600519"]
    assert sorted(data["revisions"].values()) == [2, 2, 2]
    usd = data["currencies"]["USD"]
    assert usd["symbols"]["GOOGL"] == usd["totals"] == dict(
        basis="620.00", value="660.00", floating="40.00", realized="20.00", fees="3.00", cumulative="57.00")
    overview = c.get(BASE+"?current=true").json()
    assert next(b for b in overview["balances"] if b["symbol"] == "GOOGL")["realized"] == "20"
    assert sum(bool(a["balances"]) for a in overview["accounts"]) == 2
    cny = data["currencies"]["CNY"]["totals"]
    assert cny["basis"] == "30.00" and cny["value"] is cny["cumulative"] is None


def test_closed_account_and_stale_price(portfolio):
    c, calls = portfolio
    add(c, "甲", ["GOOGL,2025-02-03,buy,1,100,1", "GOOGL,2025-02-04,sell,1,90,1"])
    assert not c.get(URL).json()["currencies"]
    assert not c.get(BASE+"?current=true").json()["balances"]
    assert not calls

    class Stale:
        def get_daily(self, symbol, start, end):
            return pd.DataFrame({"Close": [110.]}, index=pd.to_datetime([date.today()-timedelta(days=1)]))
    c.app.dependency_overrides[get_provider] = Stale
    add(c, "乙", [f"GOOGL,{date.today()},opening,2,110,0"])
    assert c.get(URL).json()["missing"] == ["GOOGL"]


def test_reentry_keeps_same_day_and_archives_previous_exit(portfolio):
    c, _ = portfolio
    account = add(c, "甲", [
        "GOOGL,2025-02-03,buy,1,100,1", "GOOGL,2025-02-04,sell,1,90,1",
        "GOOGL,2025-02-05,buy,1,100,2", "GOOGL,2025-02-06,sell,1,105,1",
        "GOOGL,2025-02-06,buy,2,101,1",
    ])
    report = c.get(URL).json()
    mark = report["currencies"]["USD"]["totals"]
    assert mark == dict(basis="202.00", value="220.00", floating="18.00",
                        realized="5.00", fees="4.00", cumulative="19.00")
    item = c.get(BASE+"?current=true").json()["accounts"][0]
    assert item["revision"] == report["revisions"][item["account"]] == 5
    assert item["balances"] == [dict(symbol="GOOGL", quantity="2", basis="202", realized="5")]
    flows = c.get(account+"/flows?symbol=GOOGL&current=true").json()
    assert flows["revision"] == 5
    assert [e["external_id"] for e in flows["entries"]] == ["ref4", "ref3", "ref2"]
    assert flows["entries"][1]["realized"] == "5"
    review = c.get(account+"/cycles?day="+date.today().isoformat()).json()["summaries"][0]
    assert review["historical"]["cumulative"] == "-12.00"
    assert review["historical"]["fees"] == "2.00"
    assert review["current"]["cumulative"] == mark["cumulative"]
    assert review["combined"]["cumulative"] == "7.00"


def test_missing_extension_only_disables_valuation(portfolio, monkeypatch):
    from api.services import account_valuation
    c, calls = portfolio
    add(c, "甲", ["GOOGL,2025-02-03,opening,10,100,0"])
    monkeypatch.setattr(account_valuation, "import_module", lambda _: object())
    assert c.get(URL).status_code == 503
    assert c.get(BASE).json()["balances"][0]["quantity"] == "10"
    assert not calls
