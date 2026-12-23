from types import SimpleNamespace

import pytest

from .test_holdings import OPEN, URL, client

PATH = URL + "/intraday"


def seed(client):
    for revision, (kind, price, fee) in enumerate([
        ("opening", 80, 4), ("buy", 60, 1), ("buy", 50, 1), ("sell", 51, 2)
    ]):
        assert client.post(URL, json=dict(OPEN, kind=kind, revision=revision, price=price, fee=fee)).is_success
    return dict(symbol="KO", day=OPEN["day"], revision=4, version=0,
                pairs=[dict(buy_id=2, sell_id=4, quantity="5")])


def test_pair_preview_save_revert_and_exclusion(client):
    pytest.importorskip("pios_core")
    body = seed(client)
    before = client.get(URL).json()
    response = client.get(PATH)
    assert "no-store" in response.headers["cache-control"]
    section, = response.json()["sections"]
    automatic = section["days"][0]
    assert automatic["pairs"][0]["buy_id"] == 3
    assert automatic["pairs"][0]["return_pct"] == "1.40"
    assert section["totals"] == dict(count=1, wins=1, gross="10.00", fees="3.00", net="7.00")
    preview = client.post(PATH, json=body).json()
    assert preview["totals"]["net"] == "-46.50"
    pair, = preview["day"]["pairs"]
    assert (pair["buy_fee"], pair["sell_fee"]) == ("0.50", "1.00")
    assert client.get(PATH).json()["sections"] == [section]
    save = dict(body, save=True)
    assert client.post(PATH, json=save, headers={"Origin": "https://other.invalid"}).status_code == 403
    assert client.post(PATH, json=save).is_success
    assert client.post(PATH, json=save).status_code == 409
    assert client.get(PATH).json()["sections"][0]["totals"] == preview["totals"]
    assert client.post(PATH, json=dict(save, version=1, pairs=[])).json()["totals"]["count"] == 0
    assert not client.get(PATH).json()["sections"][0]["days"][0]["pairs"]
    reset = client.post(PATH, json=dict(save, version=2, pairs=None)).json()
    assert reset["day"]["pairs"] == automatic["pairs"] and not reset["day"]["manual"]
    assert client.get(URL).json() == before


def test_stale_matches_do_not_reassign(client):
    pytest.importorskip("pios_core")
    body = dict(seed(client), save=True)
    for a,b,q in [(1,4,"5"),(2,3,"2"),(2,4,"11"),(2,4,"-1"),(2,4,"0.0000001")]:
        invalid = dict(body, pairs=[dict(buy_id=a, sell_id=b, quantity=q)])
        assert client.post(PATH, json=invalid).status_code == 422
    assert client.post(PATH, json=body).is_success
    edit = dict(OPEN, kind="buy", revision=4, entry_id=2, quantity=2, fee=1)
    assert client.post(URL + "/correct", json=edit).is_success
    assert client.post(PATH, json=dict(body, version=1)).status_code == 409
    section, = client.get(PATH).json()["sections"]
    assert section["days"][0]["issue"] and section["totals"]["count"] == 0
    assert client.post(URL, json=dict(kind="undo",symbol="KO",revision=5,entry_id=4)).is_success
    assert client.post(PATH, json=dict(body, revision=6, version=1, pairs=None)).is_success
    assert client.get(PATH).json()["sections"] == []


def test_only_same_day_same_asset_and_currency(client):
    pytest.importorskip("pios_core")
    body = seed(client)
    for revision,(symbol, kind, day) in enumerate([
        ("600519","buy","2025-02-03"),("600519","sell","2025-02-04"),
        ("600519","buy","2025-02-04"),("KO","buy","2025-02-04")
    ],4):
        assert client.post(URL,json=dict(OPEN, symbol=symbol,kind=kind,day=day,revision=revision)).is_success
    sections = {s["currency"]:s for s in client.get(PATH).json()["sections"]}
    assert len(sections["USD"]["days"]) == 1
    pair, = sections["CNY"]["days"][0]["pairs"]
    assert (pair["buy_id"], pair["sell_id"]) == (7,6)
    assert len(client.get(PATH,params=dict(symbol="KO")).json()["sections"]) == 1
    for buy in (5,8):
        invalid = dict(body, revision=8, pairs=[dict(buy_id=buy,sell_id=4,quantity="1")])
        assert client.post(PATH,json=invalid).status_code == 422


def test_missing_native_never_writes(client, monkeypatch):
    from api.services import intraday
    body = seed(client)
    monkeypatch.setattr(intraday,"import_module",lambda _:SimpleNamespace(API_VERSION=1))
    assert client.get(PATH).status_code == 503
    assert client.post(PATH,json=dict(body,save=True)).status_code == 503


def test_cycle_scopes_isolate_manual_and_reverse_pairs(client):
    pytest.importorskip("pios_core")
    for revision, (day, kind, qty, price) in enumerate([
        (3, "buy", 10, 100), (3, "sell", 10, 90), (4, "buy", 5, 100),
        (5, "sell", 5, 104), (5, "buy", 10, 101),
    ]):
        body = dict(OPEN, kind=kind, revision=revision, quantity=qty, price=price, fee=1,
                    day=f"2025-02-0{day}")
        assert client.post(URL, json=body).is_success
    selection = dict(symbol="KO", day=OPEN["day"], revision=5, version=0, save=True,
                     pairs=[dict(buy_id=1, sell_id=2, quantity="5")])
    assert client.post(PATH, json=selection).is_success

    def section(**params):
        board = client.get(PATH, params=params).json()
        assert board["revision"] == 5
        result, = board["sections"]
        return result

    old = section(cycle_id=1)
    assert old["days"][0]["manual"] and old["totals"]["net"] == "-51.00"
    current = section(current=True)
    assert current == section(cycle_id=3)
    assert current["totals"]["net"] == "13.50"
    pair, = current["days"][0]["pairs"]
    assert (pair["sell_id"], pair["buy_id"]) == (4, 5)
    assert section()["totals"]["net"] == "-37.50"
    assert client.get(PATH, params=dict(current=True, cycle_id=1)).status_code == 422
    assert client.get(PATH, params=dict(cycle_id=2)).status_code == 404
