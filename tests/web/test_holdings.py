from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from api.main import app, get_cache, get_config
from api.services import local_actions
from data.cache import CacheManager
from utils.env import load_toml


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "watchlist.toml"
    path.write_text('[[watchlist]]\nsymbol="KO"\nactive="weekly_macd"\n'
                    '[[watchlist]]\nsymbol="600519"\nactive="weekly_macd"\n')
    with path.open("a") as f:
        for symbol in ("510300", "SH510500", "EUV", "SPY", "BRK-B", "^VIX"):
            f.write(f'[[watchlist]]\nsymbol="{symbol}"\nactive="weekly_macd"\n')
    monkeypatch.setattr(local_actions, "WATCHLIST", path)
    cache = CacheManager(str(tmp_path / "test.db"))
    app.dependency_overrides[get_config] = lambda: load_toml(path)
    app.dependency_overrides[get_cache] = lambda: cache
    with TestClient(app, base_url="http://127.0.0.1:8000", headers={
        "Origin": "http://127.0.0.1:8000", "X-TraderBridge-Action": "confirm",
    }) as http:
        yield http
    cache.close()


URL = "/api/v1/holdings"
OPEN = dict(symbol="KO", revision=0, day="2025-02-03", kind="opening", quantity="10", price="50")


def test_watchlist_membership_and_local_only(client):
    book = client.get(URL).json()
    assert book["balances"] == []
    assert {c["symbol"]: c["currency"] for c in book["choices"]} == {
        "KO": "USD", "600519": "CNY", "EUV": "USD", "SPY": "USD", "^VIX": "XXX",
    }
    assert client.post(URL, json=OPEN, headers={"Origin": "https://other.invalid"}).status_code == 403
    assert client.post(URL, json=dict(OPEN, symbol="IBM")).status_code == 409
    for kwargs in (dict(quantity=0), dict(price=-1), dict(fee=-2), dict(quantity="NaN"),
                   dict(day=str(date.today() + timedelta(days=1))), dict(kind="execute")):
        assert client.post(URL, json=dict(OPEN, **kwargs)).status_code == 422
    assert client.get(URL).json() == book


def test_moving_cost_close_undo_and_stale_revision(client):
    assert client.post(URL, json=OPEN).is_success
    assert client.post(URL, json=OPEN).status_code == 409
    buy = dict(OPEN, kind="buy", revision=1, price=60, fee=2)
    assert client.post(URL, json=dict(buy, day="2024-01-01")).status_code == 409
    assert client.post(URL, json=buy).is_success
    sell = dict(buy, kind="sell", revision=2, quantity=5, fee=1)
    assert client.post(URL, json=dict(sell, quantity=21)).status_code == 409
    assert client.post(URL, json=sell).is_success
    book = client.get(URL).json()
    pos, = book["balances"]
    assert (pos["quantity"], pos["basis"], pos["realized"]) == (15, 825, 25)
    assert book["history"][0]["realized"] == 25
    undo = dict(symbol="KO", kind="undo", entry_id=pos["last_id"], revision=3)
    assert client.post(URL, json=dict(undo, entry_id=1)).status_code == 409
    assert client.post(URL, json=undo).is_success
    assert client.get(URL).json()["history"][0]["cancelled"]
    assert client.post(URL, json=dict(sell, revision=4, quantity=20)).is_success
    pos, = client.get(URL).json()["balances"]
    assert pos["quantity"] == pos["basis"] == 0
    assert pos["realized"] == 100


def test_open_balance_blocks_watchlist_rename_and_delete(client):
    assert client.post(URL, json=OPEN).is_success
    change = dict(revision=client.get("/api/v1/config").json()["revision"],
                  original="KO", symbol="IBM", active="weekly_macd")
    for operation in ("delete", "edit"):
        assert client.post("/api/v1/config/watchlist", json=dict(change, operation=operation)).status_code == 409
    assert client.post(URL, json=dict(OPEN, kind="sell", revision=1)).is_success
    assert client.post("/api/v1/config/watchlist", json=dict(change, operation="delete")).is_success
    assert len(client.get(URL).json()["history"]) == 2
    assert client.post(URL, json=dict(OPEN, revision=2)).status_code == 409


def test_quotes_ignore_closed_positions_and_prices_before_entry(client):
    import pandas as pd
    from api.main import get_provider

    calls = []
    today = date.today()

    class Provider:
        def get_daily(self, symbol, start, end):
            calls.append(symbol)
            day = today if symbol == "KO" else today - timedelta(days=1)
            return pd.DataFrame({"Close": [57.23]}, index=pd.to_datetime([day]))

    app.dependency_overrides[get_provider] = Provider
    assert client.get(URL + "/quotes").json() == {}
    entry = dict(OPEN, day=str(today))
    assert client.post(URL, json=entry).is_success
    assert client.post(URL, json=dict(entry, symbol="600519", revision=1)).is_success
    assert client.get(URL + "/quotes").json() == {"KO": {"close": 57.23, "day": str(today)}}
    assert calls == ["KO", "600519"]
    assert client.post(URL, json=dict(entry, kind="sell", revision=2)).is_success
    assert client.get(URL + "/quotes").json() == {}
    assert calls[-1] == "600519" and len(calls) == 3


def test_asset_roles_do_not_change_the_watchlist(client):
    before = local_actions.WATCHLIST.read_bytes()
    catalog = {item["symbol"]: item for item in client.get(URL + "/assets").json()}
    assert catalog["SH510500"]["canonical"] == "510500"
    assert catalog["510300"]["roles"] == ["indicator"]
    assert catalog["EUV"]["status"] == "pending"
    assert catalog["SPY"]["roles"] == ["benchmark", "holding"]
    assert not catalog["SNDK"]["listed"]
    assert catalog["KO"]["eligible"]
    for symbol in ("510300", "SH510500", "BRK-B", "SNDK"):
        assert not catalog[symbol]["eligible"]
        for kind in ("opening", "buy"):
            assert client.post(URL, json=dict(OPEN, symbol=symbol, kind=kind)).status_code == 409
    assert client.get(URL).json()["revision"] == 0
    choices = {row["symbol"] for row in client.get(URL).json()["choices"]}
    for i, symbol in enumerate(("EUV", "SPY", "^VIX")):
        assert symbol in choices
        for offset, kind in enumerate(("opening", "buy")):
            entry = dict(OPEN, symbol=symbol, kind=kind, revision=2 * i + offset)
            assert client.post(URL, json=entry).is_success
    assert local_actions.WATCHLIST.read_bytes() == before


def test_legacy_indicator_can_be_reduced_and_undone(client):
    from data import holdings
    from api.schemas.holdings import Entry

    cache = app.dependency_overrides[get_cache]()
    with holdings.ledger(cache.db_path, writing=True) as db:
        holdings.record(db, Entry(**dict(OPEN, symbol="510300")))
    item, = client.get(URL).json()["balances"]
    assert item["quantity"] == 10 and not item["eligible"]
    assert item["roles"] == ["indicator"]
    assert client.post(URL, json=dict(OPEN, symbol="510300", kind="buy", revision=1)).status_code == 409
    assert client.post(URL, json=dict(OPEN, symbol="510300", kind="sell", revision=1)).is_success
    assert client.post(URL, json=dict(symbol="510300", kind="undo", entry_id=2, revision=2)).is_success
    assert client.get(URL).json()["balances"][0]["quantity"] == 10


def test_manual_round_trip_cumulative_and_undo(client, monkeypatch):
    import pandas as pd
    from api.main import get_provider
    from api.services import holdings as service

    pytest.importorskip("pios_core")
    today = date.today()

    class Provider:
        def get_daily(self, symbol, start, end):
            day = today if symbol == "KO" else today - timedelta(days=1)
            return pd.DataFrame({"Close": [90]}, index=pd.to_datetime([day]))

    app.dependency_overrides[get_provider] = Provider
    entry = dict(OPEN, day=str(today), price="100")
    for revision, (kind, price, fee) in enumerate([
        ("opening", 100, 0), ("buy", 80, 1), ("sell", 82, 1)
    ]):
        assert client.post(URL, json=dict(entry, kind=kind, price=price, fee=fee, revision=revision)).is_success
    response = client.get(URL + "/valuation")
    assert "no-store" in response.headers["Cache-Control"]
    report = response.json()
    assert report["revision"] == 3 and not report["issues"]
    assert report["marks"]["KO"] == {"adjusted": "98.00", "cumulative": "-82.00", "fees": "2.00"}
    assert report["fees"] == {"USD": "2.00"}
    assert report["totals"] == {"USD": "-82.00"}
    pos, = client.get(URL).json()["balances"]
    assert pos["basis"] == 900 and pos["realized"] == -80
    assert client.post(URL, json=dict(entry, kind="sell", revision=3, price=90, fee=1)).is_success
    closed = client.get(URL + "/valuation").json()
    assert closed["marks"]["KO"] == {"adjusted": None, "cumulative": "-83.00", "fees": "3.00"}
    assert closed["totals"] == {"USD": "-83.00"}
    last = client.get(URL).json()["balances"][0]["last_id"]
    assert client.post(URL, json=dict(kind="undo", symbol="KO", revision=4, entry_id=last)).is_success
    assert client.post(URL, json=dict(entry, symbol="600519", revision=5, fee="0.75")).is_success
    marked = client.get(URL + "/valuation").json()
    assert marked["totals"] == {"USD": "-82.00", "CNY": None}
    assert marked["fees"] == {"USD": "2.00", "CNY": "0.75"}
    assert marked["marks"]["600519"] == {"adjusted": "100.00", "cumulative": None, "fees": "0.75"}
    monkeypatch.setattr(service, "import_module", lambda _: None)
    unavailable = client.get(URL + "/valuation").json()
    assert unavailable["issues"] and unavailable["quotes"]["KO"]["close"] == 90
    assert not unavailable["marks"] and not unavailable["totals"]


def test_correct_middle_entry_replays_later_sales_and_preserves_history(client):
    entries = [dict(OPEN, price=100), dict(OPEN, kind="buy", price=80, fee=1, revision=1),
               dict(OPEN, kind="sell", price=82, fee=1, revision=2)]
    for row in entries:
        assert client.post(URL, json=row).is_success
    old = client.get(URL).json()
    sale, buy, opening = old["history"]
    assert buy["editable"]
    correction = dict(entries[1], revision=3, entry_id=buy["id"], price="70", fee="2")
    assert client.post(URL + "/correct", json=correction).is_success
    saved = client.get(URL).json()
    assert saved["revision"] == 4
    assert [r["id"] for r in saved["history"]] == [sale["id"], buy["id"], opening["id"]]
    sale, buy, _ = saved["history"]
    assert sale["realized"] == -30 and buy["price"] == 70
    pos, = saved["balances"]
    assert (pos["quantity"], pos["basis"], pos["realized"]) == (10, 850, -30)
    prior, = buy["edits"]
    assert prior["price"] == "80" and prior["fee"] == "1" and prior["changed_at"].endswith("Z")
    assert client.post(URL + "/correct", json=correction).status_code == 409
    assert client.post(URL + "/correct", json=dict(correction, revision=4, quantity=15)).is_success
    revised = client.get(URL).json()
    assert revised["balances"][0]["quantity"] == 15
    assert [v["price"] for v in revised["history"][1]["edits"]] == ["70", "80"]
    assert client.post(URL, json=dict(kind="undo", symbol="KO", entry_id=sale["id"], revision=5)).is_success
    assert client.get(URL).json()["balances"][0]["basis"] == 2050


def test_correction_validates_full_history_and_rolls_back(client):
    assert client.post(URL, json=OPEN).is_success
    assert client.post(URL, json=dict(OPEN, kind="sell", revision=1, day="2025-02-04")).is_success
    before = client.get(URL).json()
    sale, opening = before["history"]
    edit = dict(OPEN, revision=2, entry_id=opening["id"], fee=0)
    url = URL + "/correct"
    assert client.post(url, json=edit, headers={"Origin": "https://other.invalid"}).status_code == 403
    for updates in (dict(quantity=0), dict(fee=-1), dict(price="NaN"), dict(kind="undo"),
                    dict(day=str(date.today()+timedelta(days=1)))):
        assert client.post(url, json=dict(edit, **updates)).status_code == 422
    for updates in ({}, dict(day="2025-02-05"), dict(quantity=9), dict(kind="sell"),
                    dict(entry_id=sale["id"]), dict(symbol="600519"), dict(entry_id=999)):
        assert client.post(url, json=dict(edit, **updates)).status_code == 409
    assert client.get(URL).json() == before
    assert client.post(url, json=dict(edit, kind="buy", day="2025-02-01", quantity=11)).is_success
    assert client.post(URL, json=dict(kind="undo", entry_id=sale["id"], revision=3, symbol="KO")).is_success
    assert client.post(url, json=dict(edit, revision=4, entry_id=sale["id"], kind="sell")).status_code == 409


def test_correction_refreshes_fee_adjusted_valuation(client):
    import pandas as pd
    from api.main import get_provider

    pytest.importorskip("pios_core")

    class Provider:
        def get_daily(self, symbol, start, end):
            return pd.DataFrame({"Close": [90]}, index=pd.to_datetime([date.today()]))

    app.dependency_overrides[get_provider] = Provider
    assert client.post(URL, json=OPEN).is_success
    entry, = client.get(URL).json()["history"]
    assert client.post(URL + "/correct", json=dict(OPEN, entry_id=entry["id"], revision=1,
                                                    quantity=2, price="90.25", fee="1.05")).is_success
    report = client.get(URL + "/valuation").json()
    assert report["revision"] == 2
    assert report["marks"]["KO"] == {"adjusted": "90.25", "fees": "1.05", "cumulative": "-1.55"}
    assert report["totals"] == {"USD": "-1.55"}
