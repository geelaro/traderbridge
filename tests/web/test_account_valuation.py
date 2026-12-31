from contextlib import closing
from datetime import date, timedelta
import sqlite3
from types import SimpleNamespace

import pandas as pd
import pytest

from api.dependencies import get_cache, get_config, get_provider
from api.services import local_actions
from utils.env import load_toml
from utils.market_calendar import us_reference_close
from .test_accounts import BASE, HEADER, READER, book, connect, preview, register

URL = BASE + "/valuation"


def stale_us_day():
    # Yesterday can still be the valid reference close on a holiday or weekend.
    reference = date.fromisoformat(us_reference_close(date.today()))
    return date.fromisoformat(us_reference_close(reference - timedelta(days=1)))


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
            return pd.DataFrame({"Close": [110.]}, index=pd.to_datetime([stale_us_day()]))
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


@pytest.fixture
def price_cache(portfolio, tmp_path):
    c, _ = portfolio
    path = tmp_path / "prices.db"
    c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=path)
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
        yield db


def test_fund_assets_local_only_and_separate_currencies(portfolio, price_cache):
    from .test_accounts import FUNDS, add_fund

    c, calls = portfolio
    url = FUNDS + "/assets"
    assert c.get(url, auth=READER).status_code == 403
    assert c.get(url).json()["items"] == []
    price_cache.execute("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,110,'sample')", (date.today().isoformat(),))
    a = add(c, "甲", ["GOOGL,2025-02-03,buy,1,100,1", "GOOGL,2025-02-04,sell,1,90,1",
                     "GOOGL,2025-02-05,buy,2,101,1"])
    b = add(c, "乙", ["GOOGL,2025-02-03,opening,1,100,0"])
    add_fund(c, a, "opening", 200, "start", debt="0")
    add_fund(c, b, "opening", 0, "debt", debt="40")
    funds = add_fund(c, b, "opening", 15, "other", currency="HKD", debt="0")
    result = c.get(url)
    assert "no-store" in result.headers["cache-control"]
    data = result.json()
    assert data["revision"] == funds["revision"]
    assert not calls
    items = {(i["account_id"], i["currency"]): i for i in data["items"]}
    first = items[a.split("/")[-1], "USD"]
    assert first["cash"] == "-15.00" and first["assets"] == "205.00"
    assert first["market_value"] == "220.00" and first["holding_pnl"] == "17.00"
    second = items[b.split("/")[-1], "USD"]
    assert second["cash"] == "-40.00" and second["assets"] == "70.00"
    assert items[b.split("/")[-1], "HKD"]["assets"] == "15.00"
    totals = {t["currency"]: t for t in data["totals"]}
    assert set(totals) == {"HKD", "USD"}
    assert totals["USD"] == dict(currency="USD", accounts=2, assets="275.00", market_value="330.00",
                                 holding_pnl="27.00", cash="-55.00", missing=[], quote_days=[date.today().isoformat()])
    assert totals["HKD"] == dict(currency="HKD", accounts=1, assets="15.00", market_value="0.00",
                                 holding_pnl="0.00", cash="15.00", missing=[], quote_days=[])
    add_fund(c, a, "borrow", 20, "loan", day="2025-02-06")
    refreshed = c.get(url).json()
    assert first in refreshed["items"] and data["totals"] == refreshed["totals"]


def test_fund_assets_missing_cash_or_quote(portfolio, price_cache, monkeypatch):
    from api.services import funds
    from .test_accounts import FUNDS, add_fund

    c, calls = portfolio
    account = add(c, "甲", [f"GOOGL,{date.today()},opening,1,100,0"])
    url = FUNDS + "/assets"

    def query(day):
        price_cache.execute("DELETE FROM ohlcv_daily")
        price_cache.execute("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,110,'sample')", (day.isoformat(),))
        data = c.get(url).json()
        item, total = data["items"][0], data["totals"][0]
        assert all(item[k] == total[k] for k in ("assets", "cash", "market_value", "holding_pnl", "missing"))
        return item

    missing = query(date.today())
    assert missing["market_value"] == "110.00" and missing["holding_pnl"] == "10.00"
    assert missing["cash"] is missing["assets"] is None
    add_fund(c, account, "opening", 250, "start", debt="10")
    stale = query(stale_us_day())
    assert stale["cash"] == "240.00" and stale["missing"] == ["GOOGL"]
    assert stale["assets"] is stale["market_value"] is stale["holding_pnl"] is None
    monkeypatch.setattr(funds, "import_module", lambda _: None)
    assert c.get(url).status_code == 503 and c.get(FUNDS).is_success
    assert not calls


def test_fund_totals_missing_balance_or_quote_stays_local_to_currency(portfolio, price_cache):
    from .test_accounts import FUNDS, add_fund

    c, calls = portfolio
    a = add(c, "甲", ["GOOGL,2025-02-03,opening,1,100,0"])
    b = add(c, "乙", ["GOOGL,2025-02-03,opening,2,90,0"])
    add_fund(c, a, "opening", 10, "usd", debt="0")
    add_fund(c, b, "opening", 50, "eur", debt="0", currency="EUR")
    price_cache.execute("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,110,'sample')", (date.today().isoformat(),))

    def totals():
        return {t["currency"]: t for t in c.get(FUNDS + "/assets").json()["totals"]}

    before = totals()
    assert before["USD"]["cash"] is before["USD"]["assets"] is None
    assert before["USD"]["market_value"] == "330.00" and before["USD"]["holding_pnl"] == "50.00"
    add_fund(c, b, "opening", 0, "usd", debt="4")
    assert totals()["USD"]["assets"] == "336.00"
    price_cache.execute("DELETE FROM ohlcv_daily")
    after = totals()
    assert after["USD"]["missing"] == ["GOOGL"] and after["USD"]["cash"] == "6.00"
    assert after["USD"]["assets"] is after["USD"]["holding_pnl"] is after["USD"]["market_value"] is None
    assert after["EUR"] == before["EUR"] and after["EUR"]["assets"] == "50.00"
    assert not calls

def test_fund_assets_use_previous_us_close_on_holiday(portfolio, price_cache, monkeypatch):
    from api.services import funds
    from .test_accounts import FUNDS, add_fund

    c, calls = portfolio
    account = add(c, "假日样本", ["GOOGL,2025-12-25,opening,1,100,0"])
    add_fund(c, account, "opening", 200, "start", debt="0", day="2025-12-25")
    class AsOf(date):
        @classmethod
        def today(cls):
            return cls(2025, 12, 25)

    monkeypatch.setattr(funds, "date", AsOf)
    price_cache.execute("INSERT INTO ohlcv_daily VALUES ('GOOGL','2025-12-24',110,'sample')")
    item = c.get(FUNDS + "/assets").json()["totals"][0]
    assert item["missing"] == [] and item["market_value"] == "110.00"
    assert item["quote_days"] == ["2025-12-24"] and not calls

def test_reference_close_holiday_and_split(monkeypatch):
    from api.services import holdings as service

    monkeypatch.setattr(service, "fetch_closes", lambda *a, **k: (
        {"GOOGL": pd.Series([110])}, {"GOOGL": "2025-12-24"}))
    choices = {"GOOGL": {"eligible": True, "currency": "USD"}}
    position = {"quantity": 1, "last_day": "2025-12-25", "reference_split_days": []}
    assert "GOOGL" in service.position_quotes(choices, {"GOOGL": position}, None)
    position["reference_split_days"] = ["2025-12-25"]
    assert not service.position_quotes(choices, {"GOOGL": position}, None)
    position.update(last_day="2025-12-26", reference_split_days=[])
    assert not service.position_quotes(choices, {"GOOGL": position}, None)

def test_combined_prefers_local_close_cache(portfolio, price_cache, monkeypatch):
    from .test_accounts import FUNDS

    c, calls = portfolio
    add(c, "甲", ["GOOGL,2025-02-03,buy,1,100,0", "600519,2025-02-03,buy,2,5,0"])
    add(c, "乙", ["GOOGL,2025-02-04,buy,1,110,0"])
    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    price_cache.executemany("INSERT INTO ohlcv_daily VALUES (?,?,?,'sample')", [
        ("GOOGL", yesterday, 120.1234567), ("GOOGL", today.isoformat(), -1),
        ("GOOGL", (today + timedelta(days=1)).isoformat(), 999),
        ("600519", (today - timedelta(days=31)).isoformat(), 15),
    ])

    statements = []
    connect_db = sqlite3.connect

    def traced(*args, **kwargs):
        db = connect_db(*args, **kwargs)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", traced)
    result = c.get(URL).json()
    assert result["quotes"] == {"GOOGL": {"day": yesterday, "close": 120.123457}}
    assert result["missing"] == calls == ["600519"]
    assert len([s for s in statements if "FROM ohlcv_daily" in s]) == 1

    calls.clear()
    statements.clear()
    totals = c.get(FUNDS + "/assets").json()["totals"]
    assert {t["currency"]: t["missing"] for t in totals} == {"CNY": ["600519"], "USD": []}
    assert not calls
    assert len([s for s in statements if "FROM ohlcv_daily" in s]) == 1
    price_cache.execute("INSERT INTO ohlcv_daily VALUES ('600519',?,5,'sample')", (today.isoformat(),))
    result = c.get(URL).json()
    assert not result["missing"] and not calls
    assert result["quotes"]["600519"]["close"] == 5


def test_stale_cached_price_does_not_trigger_provider(portfolio, price_cache):
    c, calls = portfolio
    add(c, "甲", [f"GOOGL,{date.today()},buy,1,100,0"])
    old = (date.today() - timedelta(days=15)).isoformat()
    price_cache.execute("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,110,'sample')", (old,))
    assert c.get(URL).json()["missing"] == ["GOOGL"]
    assert not calls


def test_combined_report_converts_each_trade_once(portfolio, monkeypatch):
    from api.services import holdings

    client, _ = portfolio
    add(client, "甲", ["GOOGL,2025-02-03,buy,1,100,1", "GOOGL,2025-02-04,sell,1,110,1",
                      "GOOGL,2025-02-05,buy,2,90,3", "600519,2025-02-05,buy,1,2,0"])
    original = holdings.cycle_trades
    converted = []

    def track(rows):
        trades = original(rows)
        converted.extend(t[0] for t in trades)
        return trades

    monkeypatch.setattr(holdings, "cycle_trades", track)
    report = client.get(URL).json()
    assert len(converted) == len(set(converted)) == 4
    usd = report["currencies"]["USD"]["totals"]
    assert (usd["basis"], usd["fees"], usd["cumulative"]) == ("180.00", "3.00", "37.00")
    assert report["missing"] == ["600519"]
