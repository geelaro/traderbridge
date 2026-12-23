import pandas as pd
import pytest

from api.dependencies import get_cache, get_config, get_provider
from api.services import local_actions
from data import ledger_backup
from data.cache import CacheManager
from utils.env import load_toml
from .test_accounts import BASE, READER, book, connect, register, preview

H = "/api/v1/holdings"
C = "/api/v1/decision-cards"
A = BASE + "/assign"
DAY = "2025-02-04"


@pytest.fixture
def origin(book, tmp_path):
    pytest.importorskip("pios_core")
    cache = CacheManager(str(tmp_path / "manual.db"))

    class Provider:
        def get_daily(self, symbol, start, end, **kwargs):
            return pd.DataFrame({"Close": [110]}, index=pd.to_datetime([end]))

    with connect() as c:
        c.app.dependency_overrides[get_cache] = lambda: cache
        c.app.dependency_overrides[get_config] = lambda: load_toml(local_actions.WATCHLIST)
        c.app.dependency_overrides[get_provider] = Provider
        for i, (kind, qty, price, fee) in enumerate([
            ("opening", 10, 100, 2), ("sell", 10, 90, 3), ("buy", 10, 100, 2), ("sell", 5, 104, 1)
        ]):
            trade = dict(symbol="GOOGL", revision=i, day=DAY if i >= 2 else "2025-02-03",
                         kind=kind, quantity=qty, price=price, fee=fee)
            assert c.post(H, json=trade).is_success
        yield c
    cache.close()


def test_assign_preserves_cycles_and_account_backup(origin, book, tmp_path):
    c = origin
    other, account = register(c), register(c, "长期")
    assert c.post(other + "/confirm", json=preview(c, other)).is_success
    body = dict(account=account.split("/")[-1], symbol="GOOGL")
    assert c.post(A, json=body, auth=READER).status_code == 403
    note = dict(day=DAY, symbol="GOOGL", revision=4, cycle_id=3, previous_id=0, fields=dict(reason="原判断"))
    assert c.post(C, json=note).is_success
    choice = dict(day=DAY, symbol="GOOGL", revision=4, version=0, save=True,
                  pairs=[dict(buy_id=3, sell_id=4, quantity="2")])
    assert c.post(H+"/intraday", json=choice).is_success
    before = c.get(C+"/cycles?date="+DAY).json()
    old = c.get(H).json()["history"]
    plan = c.post(A, json=body).json()
    assert plan["count"] == 4 and plan["others"] == ["测试A"]
    assert not c.get(BASE).json()["assigned"]
    confirm = dict(body, token=plan["token"])
    assert c.post(A, json=confirm).is_success
    assert c.post(A, json=confirm).status_code == 409
    assert c.post(A, json=body).status_code == 409
    assert c.get(H).json()["history"] == old
    assert c.post(H, json=dict(symbol="GOOGL", day=DAY, kind="buy", quantity=1, price=1, revision=4)).status_code == 409
    report = c.get(BASE).json()
    assert report["balances"][0]["quantity"] == "15"
    assert report["accounts"][1]["last_batch"] is None
    current = c.get(account+"/current").json()
    assert current["cycles"][0]["quantity"] == "5.000000"
    assert current["cycles"][0]["cumulative"] == "67.00"
    url = account+"/cycles"
    current = c.get(url+"?day="+DAY).json()
    assert current["summaries"] == before["summaries"]
    card = current["items"][1]
    assert card["cycle_id"] == 4 and card["reviews"][0]["fields"]["reason"] == "原判断"
    assert card["intraday"]["days"][0]["manual"]
    assert c.post(C, json=note).status_code == 409
    assert c.post(H+"/intraday", json=choice).status_code == 409
    reset = dict(choice, pairs=None, version=1)
    assert c.post(account+"/intraday", json=reset).is_success
    assert not c.get(url+"?day="+DAY).json()["items"][1]["intraday"]["days"][0]["manual"]
    update = dict(note, cycle_id=4, previous_id=card["previous_id"], fields=dict(reason="新判断"))
    assert c.post(url, json=update).is_success
    assert c.post(url, json=update).status_code == 409
    assert c.get(url+"?day="+DAY, auth=READER).status_code == 403
    sale = dict(symbol="GOOGL", day=DAY, kind="sell", quantity="5", price="110", external_id="final")
    assert c.post(account+"/confirm", json=preview(c, account, sale)).is_success
    last = c.get(url+"?day="+DAY).json()["items"][1]
    assert last["closed_on"] == DAY and len(last["reviews"]) == 2
    vault, restored = tmp_path/"test.vault", tmp_path/"restored.pios.db"
    ledger_backup.backup(book, vault, "temporary-password", accounts=True)
    ledger_backup.restore(vault, restored, "temporary-password", accounts=True)
    assert not ledger_backup.compare_accounts(restored, book)["changes"]


def test_assignment_refuses_conflicts_and_stale_preview(origin):
    c = origin
    account = register(c)
    body = dict(account=account.split("/")[-1], symbol="GOOGL")
    token = c.post(A, json=body).json()["token"]
    assert c.post(H, json=dict(symbol="GOOGL", day=DAY, kind="buy", quantity=1, price=1, revision=4)).is_success
    assert c.post(A, json=dict(body, token=token)).status_code == 409
    assert c.post(account+"/confirm", json=preview(c, account)).is_success
    assert c.post(A, json=body).status_code == 409
    assert not c.get(BASE).json()["assigned"]


def test_other_account_changes_and_cancelled_note(origin):
    c = origin
    account, other = register(c), register(c, "另一户")
    body = dict(account=account.split("/")[-1], symbol="GOOGL")
    listing = "/api/v1/decision-cards/sources"
    assert not c.get(listing, auth=READER).json()["accounts"]
    assert len(c.get(listing).json()["accounts"]) == 2
    note = dict(day=DAY, symbol="GOOGL", revision=4, cycle_id=3, previous_id=0, fields=dict(reason="已撤销"))
    assert c.post(C, json=note).is_success
    for key in (4, 3):
        assert c.post(H, json=dict(kind="undo", symbol="GOOGL", revision=8-key, entry_id=key)).is_success
    token = c.post(A, json=body).json()["token"]
    assert c.post(other+"/confirm", json=preview(c, other)).is_success
    assert c.post(A, json=dict(body, token=token)).status_code == 409
    plan = c.post(A, json=body).json()
    assert plan["others"] == ["另一户"]
    assert c.post(A, json=dict(body, token=plan["token"])).is_success
    report = c.get(account+"/cycles?day="+DAY).json()
    assert report["pending"][0]["fields"]["reason"] == "已撤销"
    assert not report["items"][0]["reviews"]
    assert report["items"][0]["cumulative"] == "-105.00"


def test_assignment_cannot_overtake_pending_review(origin, monkeypatch):
    # Model a successful transfer just before the pending review obtains its write lock.
    from data import holdings

    c = origin
    target = register(c).split("/")[-1]
    body = dict(account=target, symbol="GOOGL")
    token = c.post(A, json=body).json()["token"]
    ledger = holdings.ledger

    def interleave(path, *, writing=False):
        if writing:
            monkeypatch.setattr(holdings, "ledger", ledger)
            assert c.post(A, json=dict(body, token=token)).is_success
        return ledger(path, writing=writing)

    monkeypatch.setattr(holdings, "ledger", interleave)
    note = dict(day=DAY, symbol="GOOGL", revision=4, cycle_id=3, previous_id=0, fields=dict(reason="旧页面"))
    response = c.post(C, json=note)
    assert response.status_code == 409 and "已归户" in response.text
    assert not c.get(C+"/cycles?date="+DAY).json()["items"][1]["reviews"]
