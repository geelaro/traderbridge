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
        basis="620.00", value="660.00", floating="40.00", realized="-80.00", fees="8.00", cumulative="-48.00")
    cny = data["currencies"]["CNY"]["totals"]
    assert cny["basis"] == "30.00" and cny["value"] is cny["cumulative"] is None


def test_closed_account_and_stale_price(portfolio):
    c, calls = portfolio
    add(c, "甲", ["GOOGL,2025-02-03,buy,1,100,1", "GOOGL,2025-02-04,sell,1,90,1"])
    assert c.get(URL).json()["currencies"]["USD"]["totals"]["cumulative"] == "-12.00"
    assert not calls

    class Stale:
        def get_daily(self, symbol, start, end):
            return pd.DataFrame({"Close": [110.]}, index=pd.to_datetime([date.today()-timedelta(days=1)]))
    c.app.dependency_overrides[get_provider] = Stale
    add(c, "乙", [f"GOOGL,{date.today()},opening,2,110,0"])
    assert c.get(URL).json()["missing"] == ["GOOGL"]


def test_missing_extension_only_disables_valuation(portfolio, monkeypatch):
    from api.services import account_valuation
    c, calls = portfolio
    add(c, "甲", ["GOOGL,2025-02-03,opening,10,100,0"])
    monkeypatch.setattr(account_valuation, "import_module", lambda _: object())
    assert c.get(URL).status_code == 503
    assert c.get(BASE).json()["balances"][0]["quantity"] == "10"
    assert not calls
