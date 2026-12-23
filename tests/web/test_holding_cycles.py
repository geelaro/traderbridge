from datetime import date, timedelta

import pandas as pd
import pytest

from api.main import app, get_provider
from api.services import holdings
from .test_holdings import OPEN, URL, client

CYCLES = URL + "/cycles"
DAY = "2025-02-04"


@pytest.fixture
def sample(client):
    pytest.importorskip("pios_core")
    calls = []

    class Provider:
        def get_daily(self, symbol, start, end):
            calls.append((symbol, end))
            return pd.DataFrame({"Close": [95, 110, 999]},
                                index=pd.to_datetime([OPEN["day"], DAY, "2025-02-05"]))

    app.dependency_overrides[get_provider] = Provider
    for rev, (kind, price, qty, fee) in enumerate([
        ("opening", 100, 10, 2), ("sell", 90, 10, 3), ("buy", 100, 10, 2), ("sell", 104, 5, 1)
    ]):
        body = dict(OPEN, kind=kind, day=DAY if rev >= 2 else OPEN["day"],
                    price=price, quantity=qty, fee=fee, revision=rev)
        assert client.post(URL, json=body).is_success
    return calls


def test_reopen_and_replay_at_cutoff(client, sample):
    before = client.get(URL).json()
    assert client.get(CYCLES, params={"day": "2025-02-02"}).json()["cycles"] == []
    historic, = client.get(CYCLES, params={"day": OPEN["day"]}).json()["cycles"]
    assert sample == []
    assert historic["cycle_id"] == 1 and historic["closed_on"] == OPEN["day"]
    assert historic["entry_ids"] == [1, 2] and historic["quote"] is None
    assert historic["cumulative"] == "-105.00" and historic["fees"] == "5.00"
    assert historic["floating"] == "0.00" and historic["breakeven"] is None
    response = client.get(CYCLES, params={"day": DAY})
    assert "no-store" in response.headers["Cache-Control"]
    assert response.json()["revision"] == 4
    prior, current = response.json()["cycles"]
    assert sample == [("KO", DAY)] and prior == historic
    assert current["cycle_id"] == 3 and current["entry_ids"] == [3, 4]
    assert current["opened"] == DAY and current["closed_on"] is None
    assert current["quote"] == dict(day=DAY, close=110)
    assert current["sales"] == [[4, "20.00"]]
    assert current["basis"] == "500.00" and current["average"] == "100.00"
    assert current["adjusted"] == "96.00" and current["breakeven"] == "96.60"
    assert current["fees"] == "3.00" and current["floating"] == "50.00"
    assert current["cumulative"] == "67.00"
    assert client.get(URL).json() == before


def test_edit_merges_then_splits_and_undo_excludes_sales(client, sample):
    body = dict(OPEN, kind="buy", price=100, fee=2, entry_id=3, revision=4)
    assert client.post(URL + "/correct", json=body).is_success
    merged, = client.get(CYCLES, params={"day": DAY}).json()["cycles"]
    assert merged["cycle_id"] == 1 and merged["opened"] == OPEN["day"]
    assert merged["fees"] == "8.00" and merged["cumulative"] == "-38.00"
    assert client.post(URL + "/correct", json=dict(body, day=DAY, revision=5)).is_success
    undo = dict(kind="undo", symbol="KO", entry_id=4, revision=6)
    assert client.post(URL, json=undo).is_success
    report = client.get(CYCLES, params={"day": DAY}).json()
    assert report["revision"] == 7
    old, active = report["cycles"]
    assert old["cycle_id"] == 1 and active["cycle_id"] == 3
    assert active["entry_ids"] == [3] and active["sales"] == []
    assert active["fees"] == "2.00" and active["cumulative"] == "98.00"


def test_stale_quote_not_used(client, sample):
    class Stale:
        def get_daily(self, symbol, start, end):
            return pd.DataFrame({"Close": [123]}, index=pd.to_datetime([OPEN["day"]]))

    app.dependency_overrides[get_provider] = Stale
    old, active = client.get(CYCLES, params={"day": DAY}).json()["cycles"]
    assert old["cumulative"] == "-105.00"
    assert all(active[k] is None for k in ("quote", "floating", "value", "cumulative"))
    assert active["realized"] == "20.00" and active["fees"] == "3.00"


def test_cycle_guardrails(client, monkeypatch):
    monkeypatch.setattr(holdings, "import_module", lambda _: None)
    assert client.get(CYCLES, params={"day": str(date.today()+timedelta(days=1))}).status_code == 422
    assert client.get(CYCLES).status_code == 503
    assert client.get(URL).is_success


def test_current_currency_totals_exclude_closed_cycles_and_stale_quotes(client, sample):
    class Prices:
        def get_daily(self, symbol, start, end):
            if symbol == "KO":
                return pd.DataFrame({"Close": [110]}, index=pd.to_datetime([end]))

    app.dependency_overrides[get_provider] = Prices
    url = URL + "/current"
    response = client.get(url)
    assert "no-store" in response.headers["Cache-Control"]
    report = response.json()
    row, = report["cycles"]
    assert row["entry_ids"] == [3, 4] and report["revision"] == 4
    assert report["totals"] == {"USD": dict(basis="500.00", realized="20.00", fees="3.00",
                                          value="550.00", floating="50.00", cumulative="67.00")}
    assert client.post(URL, json=dict(OPEN, symbol="600519", fee=1, revision=4)).is_success
    totals = client.get(url).json()["totals"]
    assert totals["USD"] == report["totals"]["USD"]
    assert totals["CNY"]["fees"] == "1.00" and totals["CNY"]["cumulative"] is None
    for rev, symbol, qty in [(5, "KO", 5), (6, "600519", 10)]:
        sale = dict(OPEN, symbol=symbol, kind="sell", quantity=qty, day=DAY, revision=rev)
        assert client.post(URL, json=sale).is_success
    empty = client.get(url).json()
    assert empty["cycles"] == [] and empty["totals"] == {}
